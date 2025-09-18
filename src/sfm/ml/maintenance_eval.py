"""Offline evaluation of the three maintenance approaches under the frozen rules.

Steps (each writes result files; numbers in docs and on the site come only from these):
  features   minute rows -> window features for both recordings
  develop    fit on Feb-Mar 2020, set thresholds on April 2020, check the rule once on the
             18 April failure, freeze thresholds and models
  test       score one untouched test set once (test2020 or test2022). A second scoring is
             refused unless --rescore is given with a reason; both scorings are kept.

Run: python -m sfm.ml.maintenance_eval develop
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
from pathlib import Path

import duckdb
import joblib
import numpy as np
import pandas as pd

from sfm.features.sql import feature_names, features_select
from sfm.ml.alarms import (
    AlarmRule,
    alarms_from_scores,
    bootstrap_false_alarms_per_week,
    choose_threshold,
    evaluate_alarms,
    excluded_intervals,
    load_failures,
)
from sfm.ml.approaches import NAMES, AnomalyModel, EarlyWarningModel, RulesModel

ROOT = Path(__file__).resolve().parents[3]
FAILURES = ROOT / "reference" / "failures.yaml"
WORK = ROOT / "data" / "work"
MINUTES = WORK / "minutes"
FEATURES = WORK / "features"
MODELS = WORK / "models" / "maintenance"
RESULTS = ROOT / "results" / "maintenance"

FIT = (pd.Timestamp("2020-02-01"), pd.Timestamp("2020-04-01"))
THRESH = (pd.Timestamp("2020-04-01"), pd.Timestamp("2020-05-01"))
TEST2020_START = pd.Timestamp("2020-05-01")
POSITIVE = (pd.Timestamp("2020-04-16 00:00"), pd.Timestamp("2020-04-18 23:59"))
POSITIVE_AFTER = pd.Timestamp("2020-04-19 23:59")
RULE = AlarmRule(persistence=10, quiet=60, max_gap=60)
HORIZON_H = 48
TARGET_FA_PER_WEEK = 1.0
N_BOOT = 2000
SEED = 42


def _code_version() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                                       stderr=subprocess.DEVNULL, text=True).strip()
    except Exception:
        h = hashlib.sha256()
        for p in sorted((ROOT / "src" / "sfm").rglob("*.py")):
            h.update(p.read_bytes())
        return "src-" + h.hexdigest()[:12]


def _jsonable(o):
    if isinstance(o, (np.floating, float)):
        return None if math.isnan(float(o)) else round(float(o), 6)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, pd.Timestamp):
        return o.strftime("%Y-%m-%d %H:%M")
    if isinstance(o, dict):
        return {k: _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    return o


def _write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_jsonable(obj), indent=1) + "\n", encoding="utf-8")


# ---------- features ----------

def build_features(dataset: str) -> Path:
    src = MINUTES / f"{dataset}.parquet"
    out = FEATURES / f"{dataset}.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute(f"CREATE VIEW silver AS SELECT 'apu-01' AS device, * FROM read_parquet('{src.as_posix()}')")
    keep = tuple(f"{k}_mean" for k in ["tp2", "tp3", "h1", "dvp", "res", "oil", "cur"])
    sql = features_select("silver", ts="dataset_minute", extra_columns=keep + ("gap_minutes",))
    con.execute(f"COPY ({sql} ORDER BY dataset_minute) TO '{out.as_posix()}' (FORMAT PARQUET)")
    n = con.execute(f"SELECT COUNT(*) FROM read_parquet('{out.as_posix()}')").fetchone()[0]
    con.close()
    print(f"{dataset}: {n} feature rows, {len(feature_names())} features")
    return out


def load_features(dataset: str) -> pd.DataFrame:
    df = pd.read_parquet(FEATURES / f"{dataset}.parquet")
    df["dataset_minute"] = pd.to_datetime(df["dataset_minute"])
    return df.set_index("dataset_minute").sort_index()


# ---------- development ----------

def _between(df: pd.DataFrame, lo, hi) -> pd.DataFrame:
    return df[(df.index >= lo) & (df.index < hi)]


def _normal_mask(index: pd.DatetimeIndex, failures) -> np.ndarray:
    mask = np.ones(len(index), dtype=bool)
    for lo, hi in excluded_intervals(failures, HORIZON_H, 24):
        mask &= ~((index >= lo) & (index <= hi))
    return mask


def _early_oof(dev: pd.DataFrame, y: np.ndarray, train_mask: np.ndarray, n_folds: int = 5
               ) -> pd.Series:
    """Out-of-fold scores for normal minutes, folds blocked by calendar week.

    With one failure in the development period, the positive minutes stay in every
    training fold; only normal minutes are held out and scored.
    """
    week = dev.index.to_period("W-SUN")
    codes = pd.factorize(week)[0] % n_folds
    oof = pd.Series(np.nan, index=dev.index)
    pos = y == 1
    for k in range(n_folds):
        hold = (codes == k) & ~pos & train_mask
        fit = train_mask & ~hold
        m = EarlyWarningModel().fit(dev[fit], y[fit])
        oof[hold] = m.score(dev[hold])
    return oof


def develop() -> dict:
    failures_dev = load_failures(str(FAILURES), "metropt3", split="development")
    feats = load_features("metropt3")
    dev = feats[feats.index < TEST2020_START]
    fit = _between(dev, *FIT)
    thr_period = _between(dev, *THRESH)
    MODELS.mkdir(parents=True, exist_ok=True)

    out = {"rules": {}, "code_version": _code_version(),
           "periods": {"fit": [FIT[0], FIT[1]], "threshold": [THRESH[0], THRESH[1]]},
           "alarm_rule": {"persistence_min": RULE.persistence, "quiet_min": RULE.quiet,
                          "max_gap_min": RULE.max_gap, "horizon_h": HORIZON_H,
                          "target_false_alarms_per_week": TARGET_FA_PER_WEEK},
           "data": {"fit_minutes": len(fit), "threshold_minutes": len(thr_period)}}

    models = {}
    models["rules"] = RulesModel().fit(fit[_normal_mask(fit.index, failures_dev)])
    models["anomaly"] = AnomalyModel().fit(fit[_normal_mask(fit.index, failures_dev)])

    y = ((dev.index >= POSITIVE[0]) & (dev.index <= POSITIVE[1])).astype(int)
    unknown = (dev.index > POSITIVE[1]) & (dev.index <= POSITIVE_AFTER)
    train_mask = ~unknown
    oof = _early_oof(dev, y, train_mask)
    models["early"] = EarlyWarningModel().fit(dev[train_mask], y[train_mask])
    out["data"]["early_positive_minutes"] = int(y.sum())
    out["data"]["early_negative_minutes"] = int(((y == 0) & train_mask).sum())

    for name, m in models.items():
        if name == "early":
            thr_scores = oof.loc[thr_period.index]
        else:
            thr_scores = pd.Series(m.score(thr_period), index=thr_period.index)
        threshold = choose_threshold(thr_scores, failures_dev, RULE, TARGET_FA_PER_WEEK,
                                     HORIZON_H, 24)
        # the rule check: April including the 18 April failure, frozen threshold
        april_scores = pd.Series(m.score(thr_period), index=thr_period.index) \
            if name != "early" else thr_scores.combine_first(
                pd.Series(m.score(thr_period), index=thr_period.index))
        alarms = alarms_from_scores(april_scores, threshold, RULE)
        ev = evaluate_alarms(alarms, failures_dev, thr_period.index, HORIZON_H, 24)
        out["rules"][name] = {
            "display_name": NAMES[name],
            "threshold": threshold,
            "april_false_alarms": ev.false_alarms,
            "april_counted_weeks": ev.counted_weeks,
            "april_false_alarms_per_week": ev.false_alarms_per_week,
            "rule_check_18_april": ev.per_failure[0],
            "rule_check_independent": name != "early",
        }
        joblib.dump(m, MODELS / f"{name}.joblib")

    frozen = {name: {"threshold": out["rules"][name]["threshold"],
                     "model_sha256": hashlib.sha256((MODELS / f"{name}.joblib").read_bytes()).hexdigest()}
              for name in models}
    _write(RESULTS / "frozen.json", {"approaches": frozen, "alarm_rule": out["alarm_rule"],
                                     "code_version": out["code_version"]})
    _write(RESULTS / "development.json", out)
    return out


# ---------- test scoring ----------

def _scores_for(name: str, feats: pd.DataFrame) -> pd.Series:
    m = joblib.load(MODELS / f"{name}.joblib")
    return pd.Series(m.score(feats), index=feats.index)


def _check_frozen() -> dict:
    frozen = json.loads((RESULTS / "frozen.json").read_text())
    for name, meta in frozen["approaches"].items():
        sha = hashlib.sha256((MODELS / f"{name}.joblib").read_bytes()).hexdigest()
        if sha != meta["model_sha256"]:
            raise SystemExit(f"model {name} changed after freezing; refusing to score")
    return frozen


def score_test(which: str, rescore_reason: str | None = None) -> dict:
    log_path = RESULTS / "scoring_log.json"
    log = json.loads(log_path.read_text()) if log_path.exists() else {"scorings": []}
    previous = [s for s in log["scorings"] if s["set"] == which]
    if previous and not rescore_reason:
        raise SystemExit(f"{which} was already scored {len(previous)} time(s); "
                         "use --rescore 'reason' to score again (reported next to the first)")
    frozen = _check_frozen()

    if which == "test2020":
        feats = load_features("metropt3")
        feats = feats[feats.index >= TEST2020_START]
        failures = load_failures(str(FAILURES), "metropt3", split="test")
    else:
        feats = load_features("metropt2")
        failures = load_failures(str(FAILURES), "metropt2", split="test")

    n = len(previous) + 1
    out = {"set": which, "scoring_number": n, "rescore_reason": rescore_reason,
           "code_version": _code_version(), "minutes": len(feats),
           "period": [feats.index.min(), feats.index.max()], "approaches": {}}
    score_frames = {}
    for name, meta in frozen["approaches"].items():
        s = _scores_for(name, feats)
        score_frames[name] = s
        alarms = alarms_from_scores(s, meta["threshold"], RULE)
        ev = evaluate_alarms(alarms, failures, feats.index, HORIZON_H, 24)
        lo, hi = bootstrap_false_alarms_per_week(alarms, failures, feats.index, N_BOOT, SEED,
                                                 HORIZON_H, 24)
        d = ev.to_dict()
        d.update({"display_name": NAMES[name], "threshold": meta["threshold"],
                  "false_alarms_per_week_interval_95": [lo, hi],
                  "alarms": [{"start": a, "end": b} for a, b in zip(alarms["start"], alarms["end"])]})
        out["approaches"][name] = d

    suffix = "" if n == 1 else f"_scoring{n}"
    _write(RESULTS / f"{which}{suffix}.json", out)
    (WORK / "scores").mkdir(parents=True, exist_ok=True)
    pd.DataFrame(score_frames).to_parquet(WORK / "scores" / f"{which}{suffix}.parquet")
    log["scorings"].append({"set": which, "number": n, "reason": rescore_reason,
                            "code_version": out["code_version"]})
    _write(log_path, log)
    return out


def main() -> None:
    p = argparse.ArgumentParser(description="Maintenance evaluation")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("features")
    sub.add_parser("develop")
    t = sub.add_parser("test")
    t.add_argument("which", choices=["test2020", "test2022"])
    t.add_argument("--rescore", default=None)
    a = p.parse_args()
    if a.cmd == "features":
        build_features("metropt3")
        build_features("metropt2")
    elif a.cmd == "develop":
        r = develop()
        print(json.dumps(_jsonable(r["rules"]), indent=1))
    else:
        r = score_test(a.which, a.rescore)
        print(json.dumps(_jsonable({k: {kk: v[kk] for kk in ("warned_text", "median_lead_time_hours",
              "false_alarms_per_week", "false_alarms_per_week_interval_95")}
              for k, v in r["approaches"].items()}), indent=1))


if __name__ == "__main__":
    main()
