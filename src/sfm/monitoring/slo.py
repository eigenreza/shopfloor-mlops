"""Service-level objectives and error budgets.

An objective says what share of events must be good (for example 95% of hours with data
delay under 90 minutes). The error budget is the allowed share of bad events; budget left is
the part of it not yet used over the window."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

_MINUTE = timedelta(minutes=1)


@dataclass(frozen=True)
class Slo:
    name: str
    target: float
    description: str
    window_days: int = 30


def evaluate_slo(slo: Slo, good: int, total: int) -> dict:
    out = {"name": slo.name, "target": slo.target, "description": slo.description,
           "window_days": slo.window_days, "good": good, "total": total}
    if total == 0:
        return out | {"achieved": None, "met": None, "budget_left": None, "budget_spent": None}
    achieved = good / total
    allowed_bad = (1 - slo.target) * total
    used = total - good
    left = max(0.0, 1 - used / allowed_bad) if allowed_bad > 0 else (1.0 if used == 0 else 0.0)
    return out | {"achieved": achieved, "met": achieved >= slo.target, "budget_left": left,
                  "budget_spent": left == 0.0}


SLOS = [
    Slo("Data delay", 0.95, "hours in which data from sensor to score arrives within 90 minutes"),
    Slo("Scheduled runs", 0.98, "scheduled runs that finish successfully"),
    Slo("Quality checks", 0.99, "batches that pass every quality check at the landing"),
]


def delivery_timing(runs: list[dict]) -> list[dict]:
    """Per run: delivery delay of the oldest minute delivered in that run (end of run minus that
    minute) and freshness (end of run minus the newest scored minute). Both come from the newest
    minute in silver after each run, so an outage shows as rising freshness while nothing arrives
    and as a long delay in the run that catches up."""
    out, prev = [], None
    for r in runs:
        newest, end = r.get("newest_silver_minute"), r.get("end")
        if r.get("status") != "succeeded" or not newest or not end:
            out.append({"start": r["start"], "delay_minutes": None, "freshness_minutes": None})
            continue
        newest_t, end_t = _ts(newest), _ts(end)
        delay = None
        if prev is not None and newest_t > prev:
            delay = round((end_t - (prev + _MINUTE)).total_seconds() / 60, 1)
        out.append({"start": r["start"], "delay_minutes": delay,
                    "freshness_minutes": round((end_t - newest_t).total_seconds() / 60, 1)})
        prev = newest_t if prev is None or newest_t > prev else prev
    return out


def hourly_delay(runs: list[dict]) -> dict:
    """Worst of delivery delay and freshness per clock hour (the event for the data-delay objective)."""
    import pandas as pd

    hours: dict = {}
    for t in delivery_timing(runs):
        vals = [v for v in (t["delay_minutes"], t["freshness_minutes"]) if v is not None]
        if vals:
            h = pd.Timestamp(t["start"]).floor("h")
            hours[h] = max(hours.get(h, 0.0), max(vals))
    return hours


def _ts(v):
    import pandas as pd

    t = pd.Timestamp(v)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")

