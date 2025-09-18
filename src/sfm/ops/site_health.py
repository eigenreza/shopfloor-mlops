"""Site data for Overview and Machine health.

Live periods (last 7 and 30 days) are cut from the replay at the publish time; the test
periods show the untouched data in the dataset's own dates with the frozen evaluation numbers.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import joblib
import pandas as pd

from sfm.common.replay import ReplayClock
from sfm.ml.alarms import (
    AlarmRule,
    alarms_from_scores,
    bootstrap_false_alarms_per_week,
    evaluate_alarms,
    load_failures,
)
from sfm.ml.approaches import NAMES
from sfm.ml.explain import WORDS, contributions

ROOT = Path(__file__).resolve().parents[3]
WORK = ROOT / "data" / "work"
RESULTS = ROOT / "results" / "maintenance"
APPROACHES = ["rules", "anomaly", "early"]
DS_START, DS_END = pd.Timestamp("2020-05-01"), pd.Timestamp("2020-09-01 04:00")
PERIODS = {"7d": {"days": 7, "step": "10min"}, "30d": {"days": 30, "step": "30min"},
           "test2020": {"step": "2h"}, "test2022": {"step": "2h"}}
SIGNALS = {"tp2": ("Compressor pressure", "bar"), "tp3": ("Panel pressure", "bar"),
           "h1": ("Separator filter pressure", "bar"), "dvp": ("Dryer tower pressure drop", "bar"),
           "res": ("Reservoir pressure", "bar"), "oil": ("Oil temperature", "°C"),
           "cur": ("Motor current", "A")}
TYPE_WORDS = {"air_leak": "Air leak, reported", "oil_leak": "Oil leak, reported"}


def _trained_on(name: str) -> set[str]:
    """Failures an approach learned from: the early-warning model is trained on the
    development failure, so that failure is not a test of it."""
    if name != "early":
        return set()
    import yaml

    doc = yaml.safe_load((ROOT / "reference" / "failures.yaml").read_text(encoding="utf-8"))
    return {r["id"] for r in doc["metropt3"] if r.get("split") == "development"}


def iso(t: pd.Timestamp) -> str:
    return pd.Timestamp(t).strftime("%Y-%m-%dT%H:%M:%SZ")


def _r(x, nd=3):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    return round(float(x), nd)


class Sources:
    def __init__(self):
        self.frozen = json.loads((RESULTS / "frozen.json").read_text())
        self.scores = {ds: pd.read_parquet(WORK / "scores" / f"full_{ds}.parquet") for ds in ("metropt3", "metropt2")}
        self.feats = {}
        self.models = {n: joblib.load(WORK / "models" / "maintenance" / f"{n}.joblib") for n in APPROACHES}
        self.minutes = {}
        ref = self.features("metropt3")
        self.reference = ref[(ref.index >= "2020-02-01") & (ref.index < "2020-04-01")]

    def features(self, ds):
        if ds not in self.feats:
            f = pd.read_parquet(WORK / "features" / f"{ds}.parquet")
            f["dataset_minute"] = pd.to_datetime(f["dataset_minute"])
            self.feats[ds] = f.set_index("dataset_minute").sort_index()
        return self.feats[ds]

    def minute_rows(self, ds):
        if ds not in self.minutes:
            m = pd.read_parquet(WORK / "minutes" / f"{ds}.parquet")
            m["dataset_minute"] = pd.to_datetime(m["dataset_minute"])
            self.minutes[ds] = m.set_index("dataset_minute").sort_index()
        return self.minutes[ds]

    def threshold(self, name):
        return self.frozen["approaches"][name]["threshold"]


def _top(src: Sources, ds: str, name: str, s, e) -> list[str]:
    rows = src.features(ds).loc[s:e]
    if rows.empty:
        return []
    return [WORDS.get(k, k) for k, v in contributions(name, src.models[name], rows, src.reference)[:3] if v > 0]


def _series(scores: pd.Series, step: str, to_time) -> list[dict]:
    s = scores.resample(step).max().dropna()
    return [{"t": iso(to_time(t)), "s": _r(v)} for t, v in s.items()]


def period_view(src: Sources, period: str, name: str, now: pd.Timestamp, clock: ReplayClock) -> dict:
    """Score series, alarms, failures and lead-time brackets for one period and approach."""
    if period in ("7d", "30d"):
        ds = "metropt3"
        pos = clock.position(now)
        start_ds = pos.dataset_time - pd.Timedelta(days=PERIODS[period]["days"])
        end_ds = pos.dataset_time
        def to_time(t, clock=clock):
            return clock.replay_time(pd.Timestamp(t))
        failures = [f for f in load_failures(str(ROOT / "reference" / "failures.yaml"), ds)
                    if f.end <= end_ds and f.end >= start_ds]
        clock_label = "replay"
    else:
        ds = "metropt3" if period == "test2020" else "metropt2"
        res = json.loads((RESULTS / f"{period}.json").read_text())
        start_ds, end_ds = pd.Timestamp(res["period"][0]), pd.Timestamp(res["period"][1])
        def to_time(t):
            return pd.Timestamp(t)
        failures = load_failures(str(ROOT / "reference" / "failures.yaml"), ds, split="test")
        clock_label = "dataset"
    sc = src.scores[ds][name]
    sc = sc[(sc.index > start_ds) & (sc.index <= end_ds)]
    thr = src.threshold(name)
    alarms = alarms_from_scores(sc, thr, AlarmRule()) if len(sc) else pd.DataFrame(columns=["start", "end"])
    alarm_rows = []
    for i, (s, e) in enumerate(zip(alarms["start"], alarms["end"]), 1):
        related = next((f.id for f in failures if f.start - pd.Timedelta(hours=48) <= s <= f.end), None)
        alarm_rows.append({"id": f"{name[0].upper()}-{period}-{i:03d}", "start": iso(to_time(s)), "end": iso(to_time(e)),
                           "dataset_start": s.strftime("%Y-%m-%d %H:%M"),
                           "duration_minutes": int((e - s) / pd.Timedelta(minutes=1)) + 1,
                           "peak": _r(sc.loc[s:e].max()), "top_signals": _top(src, ds, name, s, e),
                           "related_failure": related})
    fail_rows = []
    for f in failures:
        first = next((a for a in alarm_rows if a["related_failure"] == f.id), None)
        lead = _r((f.start - pd.Timestamp(first["dataset_start"])) / pd.Timedelta(hours=1), 1) if first else None
        fail_rows.append({"id": f.id, "label": TYPE_WORDS[f.type], "start": iso(to_time(f.start)),
                          "end": iso(to_time(f.end)), "dataset_start": f.start.strftime("%Y-%m-%d %H:%M"),
                          "first_alarm": first["start"] if first else None, "lead_time_hours": lead,
                          "trained_on": f.id in _trained_on(name)})
    return {"period": period, "approach": name, "approach_name": NAMES[name], "clock": clock_label,
            "start": iso(to_time(start_ds)), "end": iso(to_time(end_ds)),
            "dataset_start": start_ds.strftime("%Y-%m-%d %H:%M"), "dataset_end": end_ds.strftime("%Y-%m-%d %H:%M"),
            "threshold": _r(thr), "step": PERIODS[period]["step"],
            "points": _series(sc, PERIODS[period]["step"], to_time),
            "alarms": alarm_rows, "failures": fail_rows}


def period_table(src: Sources, period: str, now: pd.Timestamp, clock: ReplayClock) -> dict:
    """Comparison table: failures warned, median lead time, false alarms per week with interval."""
    rows = {}
    if period.startswith("test"):
        res = json.loads((RESULTS / f"{period}.json").read_text())
        for name, r in res["approaches"].items():
            lo, hi = r["false_alarms_per_week_interval_95"]
            rows[name] = {"warned": r["failures_warned"], "of": r["failures_total"],
                          "median_lead_hours": _r(r["median_lead_time_hours"], 1),
                          "false_alarms_per_week": _r(r["false_alarms_per_week"], 2),
                          "interval": [_r(lo, 2), _r(hi, 2)], "false_alarms": r["false_alarms"],
                          "counted_weeks": _r(r["counted_weeks"], 1),
                          "per_failure": r["per_failure"]}
        note = "Thresholds were fixed before these periods were seen. Scored once."
    else:
        pos = clock.position(now)
        end_ds = pos.dataset_time
        start_ds = end_ds - pd.Timedelta(days=PERIODS[period]["days"])
        failures = [f for f in load_failures(str(ROOT / "reference" / "failures.yaml"), "metropt3")
                    if start_ds - pd.Timedelta(hours=48) <= f.start and f.end <= end_ds]
        for name in APPROACHES:
            sc = src.scores["metropt3"][name]
            sc = sc[(sc.index > start_ds) & (sc.index <= end_ds)]
            a = alarms_from_scores(sc, src.threshold(name), AlarmRule())
            ev = evaluate_alarms(a, failures, sc.index, 48, 24)
            lo, hi = bootstrap_false_alarms_per_week(a, failures, sc.index, 2000, 42, 48, 24, min_days_per_week=3)
            # a failure the approach learned from is not counted as a test of it
            skip = _trained_on(name)
            pf = [p for p in ev.per_failure if p["id"] not in skip]
            leads = [p["lead_time_hours"] for p in pf if p["warned"]]
            rows[name] = {"warned": sum(p["warned"] for p in pf), "of": len(pf),
                          "trained_on": len(ev.per_failure) - len(pf),
                          "median_lead_hours": _r(float(pd.Series(leads).median()), 1) if leads else None,
                          "false_alarms_per_week": _r(ev.false_alarms_per_week, 2) if ev.counted_weeks >= 1 else None,
                          "interval": [_r(lo, 2), _r(hi, 2)] if ev.counted_weeks >= 2 else None,
                          "false_alarms": ev.false_alarms, "counted_weeks": _r(ev.counted_weeks, 1)}
        note = "Live replay: failures count only once the maintenance report is in."
    return {"period": period, "rows": rows, "note": note}


def signals_view(src: Sources, period: str, now: pd.Timestamp, clock: ReplayClock) -> dict:
    if period in ("7d", "30d"):
        ds = "metropt3"
        end_ds = clock.position(now).dataset_time
        start_ds = end_ds - pd.Timedelta(days=PERIODS[period]["days"])
        def to_time(t, clock=clock):
            return clock.replay_time(pd.Timestamp(t))
    else:
        res = json.loads((RESULTS / f"{period}.json").read_text())
        ds = "metropt3" if period == "test2020" else "metropt2"
        start_ds, end_ds = pd.Timestamp(res["period"][0]), pd.Timestamp(res["period"][1])
        def to_time(t):
            return pd.Timestamp(t)
    m = src.minute_rows(ds)
    m = m[(m.index > start_ds) & (m.index <= end_ds)]
    step = "1h" if period == "7d" else ("3h" if period == "30d" else "6h")
    out = []
    for k, (label, unit) in SIGNALS.items():
        s = m[f"{k}_mean"].resample(step).mean().dropna()
        out.append({"key": k, "label": label, "unit": unit,
                    "points": [{"t": iso(to_time(t)), "v": _r(v, 2)} for t, v in s.items()]})
    return {"period": period, "step": step, "signals": out}


def details() -> dict:
    dev = json.loads((RESULTS / "development.json").read_text())
    expl = json.loads((RESULTS / "explanations.json").read_text())
    value = json.loads((RESULTS / "value.json").read_text())
    return {"alarm_rule": dev["alarm_rule"], "thresholds": {k: _r(v["threshold"]) for k, v in dev["rules"].items()},
            "april_check": {k: v["rule_check_18_april"] | {"independent": v["rule_check_independent"]}
                            for k, v in dev["rules"].items()},
            "explanations": expl, "value": value}


def overview(src: Sources, now: pd.Timestamp, clock: ReplayClock) -> tuple[dict, dict]:
    v7 = period_view(src, "7d", "rules", now, clock)
    pos = clock.position(now)
    last_alarm = v7["alarms"][-1] if v7["alarms"] else None
    open_alarm = bool(last_alarm and pd.Timestamp(last_alarm["end"]) >= now - pd.Timedelta(minutes=60))
    in_failure = any(pd.Timestamp(f["start"]) <= now <= pd.Timestamp(f["end"]) for f in v7["failures"])
    day = [a for a in v7["alarms"] if pd.Timestamp(a["start"]) > now - pd.Timedelta(hours=24)]
    m = src.minute_rows("metropt3")
    last = m[m.index <= pos.dataset_time].index.max()
    status = {"state": "alarm" if in_failure else ("warning" if open_alarm else "normal"),
              "warnings_24h": len(day), "warnings_7d": len(v7["alarms"]),
              "open_alarm": last_alarm if open_alarm else None,
              "last_data_utc": iso(clock.replay_time(last)), "last_dataset_minute": last.strftime("%Y-%m-%d %H:%M"),
              "replay_cycle": pos.cycle, "model": "Rules", "generated_utc": iso(now)}
    return status, v7
