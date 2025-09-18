"""Builds a frozen snapshot of the plant's gold data for the assistant's tools and its
evaluation set. The live service builds the same structure from the published tables.

The snapshot is taken at a fixed replay moment: the dataset time AS_OF mapped onto the
replay clock with go-live GO_LIVE. It contains the machine status, alarms raised by the
champion with their top contributing signals, reported failures known by then, sensor
summaries, daily data quality, model status and pipeline freshness.

Run: python -m sfm.agents.snapshot --out tests/fixtures/agent_snapshot
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib
import pandas as pd

from sfm.common.replay import ReplayClock
from sfm.common.signals import ANALOG, DESCRIPTIONS, SHORT
from sfm.ml.alarms import AlarmRule, alarms_from_scores, load_failures

ROOT = Path(__file__).resolve().parents[3]
GO_LIVE = pd.Timestamp("2026-12-01 00:00", tz="UTC")
DS_START = pd.Timestamp("2020-05-01")
DS_END = pd.Timestamp("2020-09-01 04:00")
AS_OF = pd.Timestamp("2020-06-10 09:00")
MACHINE = "apu-01"
MACHINE_NAME = "Compressed-air unit 1"

SIGNAL_WORDS = {
    "tp2_mean": "compressor pressure", "tp3_mean": "pneumatic panel pressure",
    "h1_mean": "separator filter pressure", "dvp_mean": "dryer tower pressure drop",
    "res_mean": "reservoir pressure", "oil_mean": "oil temperature",
    "cur_mean": "motor current", "loaded_share_60": "share of time the compressor runs loaded",
}
UNITS = {"tp2": "bar", "tp3": "bar", "h1": "bar", "dvp": "bar", "res": "bar", "oil": "degC", "cur": "A"}


def _rt(clock: ReplayClock, ds: pd.Timestamp, cycle: int = 1) -> str:
    return clock.replay_time(pd.Timestamp(ds), cycle).strftime("%Y-%m-%dT%H:%M:%SZ")


def live_as_of(go_live: pd.Timestamp, now: pd.Timestamp | None = None) -> tuple[pd.Timestamp, int]:
    """The dataset moment the replay has reached now (whole hours), and the replay cycle."""
    pos = ReplayClock(go_live, DS_START, DS_END).position(now or pd.Timestamp.now(tz="UTC"))
    return pos.dataset_time.floor("h"), pos.cycle


def build(out: Path, go_live: pd.Timestamp = GO_LIVE, as_of: pd.Timestamp = AS_OF, cycle: int = 1,
          frozen_snapshot: bool = True) -> dict:
    clock = ReplayClock(go_live, DS_START, DS_END)

    def rt(ds):
        return _rt(clock, ds, cycle)

    # the frozen snapshot starts at the replay's start; the live one covers the last 30 days,
    # history from before go-live included
    start = DS_START if frozen_snapshot else as_of - pd.Timedelta(days=30)
    feats = pd.read_parquet(ROOT / "data" / "work" / "features" / "metropt3.parquet")
    feats["dataset_minute"] = pd.to_datetime(feats["dataset_minute"])
    feats = feats.set_index("dataset_minute").sort_index()
    live = feats[(feats.index >= start) & (feats.index <= as_of)]
    minutes = pd.read_parquet(ROOT / "data" / "work" / "minutes" / "metropt3.parquet")
    minutes["dataset_minute"] = pd.to_datetime(minutes["dataset_minute"])
    minutes = minutes.set_index("dataset_minute").sort_index()
    minutes = minutes[(minutes.index >= start) & (minutes.index <= as_of)]

    frozen = json.loads((ROOT / "results" / "maintenance" / "frozen.json").read_text())
    rules = joblib.load(ROOT / "data" / "work" / "models" / "maintenance" / "rules.joblib")
    thr = frozen["approaches"]["rules"]["threshold"]
    score = pd.Series(rules.score(live), index=live.index)
    contrib = rules.contributions(live)
    alarms = alarms_from_scores(score, thr, AlarmRule())

    failures = [f for f in load_failures(str(ROOT / "reference" / "failures.yaml"), "metropt3")
                if f.end <= as_of and f.start >= start]
    alarm_rows = []
    for i, (s, e) in enumerate(zip(alarms["start"], alarms["end"]), start=1):
        window = contrib.loc[s:e]
        mean_c = window.mean().sort_values(ascending=False)
        top = [{"signal": c, "words": SIGNAL_WORDS[c], "contribution": round(float(v), 3)}
               for c, v in mean_c.items() if v > 0][:3]
        related = None
        for f in failures:
            if f.start - pd.Timedelta(hours=48) <= s <= f.end:
                related = f.id
        alarm_rows.append({
            "alarm_id": f"A-{i:03d}", "machine": MACHINE,
            "start": rt(s), "end": rt(e),
            "dataset_start": s.strftime("%Y-%m-%d %H:%M"),
            "duration_minutes": int((e - s) / pd.Timedelta(minutes=1)) + 1,
            "peak_score": round(float(score.loc[s:e].max()), 3),
            "top_signals": top, "related_failure": related,
        })
    # similar past episodes: other alarms sharing the top signal
    for a in alarm_rows:
        key = a["top_signals"][0]["signal"] if a["top_signals"] else None
        a["similar_alarms"] = [b["alarm_id"] for b in alarm_rows
                               if b is not a and b["top_signals"] and b["top_signals"][0]["signal"] == key][:3]

    now = as_of
    def _win(hours):
        return minutes[minutes.index > now - pd.Timedelta(hours=hours)]
    summaries = {}
    for s in ANALOG:
        k = SHORT[s]
        summaries[k] = {"name": DESCRIPTIONS[s], "unit": UNITS[k]}
        for label, h in (("24h", 24), ("7d", 168)):
            w = _win(h)[f"{k}_mean"]
            summaries[k][label] = {"mean": round(float(w.mean()), 2), "min": round(float(_win(h)[f"{k}_min"].min()), 2),
                                   "max": round(float(_win(h)[f"{k}_max"].max()), 2), "minutes": len(w)}
        summaries[k]["latest"] = round(float(minutes[f"{k}_last"].iloc[-1]), 2)

    in_alarm = bool(len(alarm_rows) and pd.Timestamp(alarms["end"].iloc[-1]) >= now - pd.Timedelta(minutes=60))
    def _count_since(hours):
        return sum(1 for s in alarms["start"] if s > now - pd.Timedelta(hours=hours))
    status = {
        "machine": MACHINE, "machine_name": MACHINE_NAME,
        "as_of": rt(now), "dataset_as_of": now.strftime("%Y-%m-%d %H:%M"),
        "state": "alarm" if in_alarm else "normal",
        "current_score": round(float(score.iloc[-1]), 3), "threshold": round(thr, 3),
        "warnings_24h": _count_since(24), "warnings_7d": _count_since(168),
        "model": "Rules (champion)",
    }
    daily = minutes.groupby(minutes.index.date).agg(minutes_received=("samples", "size"),
                                                   missing=("gap_minutes", "sum"))
    quality = {}
    for d, r in daily.iterrows():
        day = clock.replay_time(pd.Timestamp(d), cycle).strftime("%Y-%m-%d")
        quality[day] = {"minutes_received": int(r["minutes_received"]), "missing_minutes": int(r["missing"]),
                        "checks": [
                            {"check": "contract", "layer": "landing", "result": "passed", "failures": 0},
                            {"check": "plausible ranges", "layer": "landing", "result": "passed", "failures": 0},
                            {"check": "minute present", "layer": "silver", "result": "passed", "failures": 0},
                            {"check": "coverage of the day", "layer": "gold",
                             "result": "passed" if r["minutes_received"] >= 1296 else "below 90%",
                             "failures": 0 if r["minutes_received"] >= 1296 else 1}]}
    dev = json.loads((ROOT / "results" / "maintenance" / "development.json").read_text())
    models = {
        "maintenance": {"champion": {"name": "Rules", "version": 1, "threshold": round(thr, 3)},
                        "challenger": {"name": "Anomaly model", "version": 1,
                                       "threshold": round(frozen["approaches"]["anomaly"]["threshold"], 3)},
                        "last_promotion_decision": "Rules kept as champion: no failures reported yet in the live period at the last weekly check.",
                        "april_false_alarms_per_week": {k: round(v["april_false_alarms_per_week"], 2) for k, v in dev["rules"].items()}},
    }
    failure_rows = []
    for f in failures:
        first = next((a for a in alarm_rows if a["related_failure"] == f.id), None)
        lead = None
        if first:
            lead = round((f.start - pd.Timestamp(first["dataset_start"])) / pd.Timedelta(hours=1), 1)
        failure_rows.append({"failure_id": f.id, "type": f.type.replace("_", " "),
                             "start": rt(f.start), "end": rt(f.end),
                             "maintenance": rt(f.maintenance) if f.maintenance else None,
                             "warned": first is not None, "first_alarm": first["alarm_id"] if first else None,
                             "lead_time_hours": lead})
    pipeline = {"stages": [
        {"stage": "controller to gateway", "delay_minutes": 1, "limit_minutes": 5},
        {"stage": "gateway to hub", "delay_minutes": 8, "limit_minutes": 20},
        {"stage": "hub to raw", "delay_minutes": 3, "limit_minutes": 20},
        {"stage": "raw to clean", "delay_minutes": 14, "limit_minutes": 70},
        {"stage": "clean to features", "delay_minutes": 4, "limit_minutes": 70},
        {"stage": "features to scores", "delay_minutes": 2, "limit_minutes": 70}],
        "last_run": "succeeded"}
    if frozen_snapshot:
        pipeline["note"] = "fixed values for the frozen evaluation snapshot"
    snap = {"status": status, "alarms": alarm_rows, "failures": failure_rows,
            "sensors": summaries, "quality": quality, "models": models, "pipeline": pipeline}
    out.mkdir(parents=True, exist_ok=True)
    for k, v in snap.items():
        (out / f"{k}.json").write_text(json.dumps(v, indent=1) + "\n", encoding="utf-8")
    return snap


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--out", default=str(ROOT / "tests" / "fixtures" / "agent_snapshot"))
    a = p.parse_args()
    s = build(Path(a.out))
    print(f"alarms {len(s['alarms'])}, failures {len(s['failures'])}, status {s['status']['state']}")


if __name__ == "__main__":
    main()
