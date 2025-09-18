"""Alarm rule and alarm evaluation for per-minute machine-health scores.

An alarm starts when the score stays above its threshold for `persistence` consecutive
minutes and clears after `quiet` consecutive minutes at or below it. Missing minutes
neither extend nor clear an alarm; a gap longer than `max_gap` minutes ends it.

Evaluation follows the frozen rules: a failure is warned if an alarm starts within the
warning horizon before its start or during its window; false alarms are counted only
outside each failure's horizon, window and maintenance period.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

MINUTE = pd.Timedelta(minutes=1)
WEEK_MINUTES = 7 * 24 * 60


@dataclass(frozen=True)
class AlarmRule:
    persistence: int = 10
    quiet: int = 60
    max_gap: int = 60


@dataclass(frozen=True)
class Failure:
    id: str
    start: pd.Timestamp
    end: pd.Timestamp
    type: str
    maintenance: pd.Timestamp | None = None


def load_failures(path: str, dataset: str, split: str | None = None) -> list[Failure]:
    import yaml

    with open(path, encoding="utf-8") as fh:
        doc = yaml.safe_load(fh)
    out = []
    for row in doc[dataset]:
        if split is not None and row.get("split") != split:
            continue
        out.append(
            Failure(
                id=row["id"],
                start=pd.Timestamp(row["start"]),
                end=pd.Timestamp(row["end"]),
                type=row["type"],
                maintenance=pd.Timestamp(row["maintenance"]) if row.get("maintenance") else None,
            )
        )
    return out


def alarms_from_scores(scores: pd.Series, threshold: float, rule: AlarmRule = AlarmRule()
                       ) -> pd.DataFrame:
    """Turn a per-minute score series into alarm events with columns start and end.

    `end` is the last minute the score was above the threshold before the alarm cleared.
    """
    s = scores.dropna().sort_index()
    events: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    if s.empty:
        return pd.DataFrame(columns=["start", "end"])

    times = s.index.to_numpy()
    above = (s.to_numpy() > threshold)
    gap_limit = np.timedelta64(rule.max_gap, "m")

    run = 0              # consecutive minutes above (before an alarm opens)
    in_alarm = False
    start = last_above = None
    below_run = 0
    prev_t = None

    for t, a in zip(times, above):
        if prev_t is not None and (t - prev_t) > gap_limit:
            if in_alarm:
                events.append((start, last_above))
                in_alarm = False
            run = 0
            below_run = 0
        if a:
            if in_alarm:
                last_above = t
                below_run = 0
            else:
                run += 1
                if run >= rule.persistence:
                    in_alarm = True
                    start = t
                    last_above = t
                    below_run = 0
        else:
            run = 0
            if in_alarm:
                below_run += 1
                if below_run >= rule.quiet:
                    events.append((start, last_above))
                    in_alarm = False
                    below_run = 0
        prev_t = t

    if in_alarm:
        events.append((start, last_above))

    return pd.DataFrame(
        [{"start": pd.Timestamp(a), "end": pd.Timestamp(b)} for a, b in events],
        columns=["start", "end"],
    )


def excluded_intervals(failures: Sequence[Failure], horizon_hours: float = 48,
                       default_maintenance_hours: float = 24
                       ) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """Closed intervals excluded from false-alarm counting, one per failure."""
    out = []
    for f in failures:
        lo = f.start - pd.Timedelta(hours=horizon_hours)
        hi = f.maintenance if f.maintenance is not None else \
            f.end + pd.Timedelta(hours=default_maintenance_hours)
        out.append((lo, max(hi, f.end)))
    return out


def _in_any(ts: pd.Timestamp, intervals) -> bool:
    return any(lo <= ts <= hi for lo, hi in intervals)


def _counted_mask(index: pd.DatetimeIndex, intervals) -> np.ndarray:
    mask = np.ones(len(index), dtype=bool)
    for lo, hi in intervals:
        mask &= ~((index >= lo) & (index <= hi))
    return mask


@dataclass
class AlarmEvaluation:
    per_failure: list[dict]
    false_alarms: int
    counted_minutes: int
    alarm_minutes: int
    false_alarm_starts: list[pd.Timestamp] = field(default_factory=list)

    @property
    def n_failures(self) -> int:
        return len(self.per_failure)

    @property
    def warned(self) -> int:
        return sum(1 for p in self.per_failure if p["warned"])

    @property
    def warned_text(self) -> str:
        return f"{self.warned} of {self.n_failures}"

    @property
    def counted_weeks(self) -> float:
        return self.counted_minutes / WEEK_MINUTES

    @property
    def false_alarms_per_week(self) -> float:
        return self.false_alarms / self.counted_weeks if self.counted_minutes else math.nan

    @property
    def alarm_minutes_per_week(self) -> float:
        return self.alarm_minutes / self.counted_weeks if self.counted_minutes else math.nan

    @property
    def share_in_alarm(self) -> float:
        return self.alarm_minutes / self.counted_minutes if self.counted_minutes else math.nan

    @property
    def median_lead_time_hours(self) -> float | None:
        leads = [p["lead_time_hours"] for p in self.per_failure if p["warned"]]
        return float(np.median(leads)) if leads else None

    def to_dict(self) -> dict:
        return {
            "failures_warned": self.warned,
            "failures_total": self.n_failures,
            "warned_text": self.warned_text,
            "median_lead_time_hours": self.median_lead_time_hours,
            "false_alarms": self.false_alarms,
            "counted_weeks": self.counted_weeks,
            "false_alarms_per_week": self.false_alarms_per_week,
            "alarm_minutes": self.alarm_minutes,
            "alarm_minutes_per_week": self.alarm_minutes_per_week,
            "share_in_alarm": self.share_in_alarm,
            "per_failure": [
                {**p, "first_alarm": str(p["first_alarm"]) if p["first_alarm"] is not None else None}
                for p in self.per_failure
            ],
        }


def evaluate_alarms(alarms: pd.DataFrame, failures: Sequence[Failure],
                    data_index: pd.DatetimeIndex, horizon_hours: float = 48,
                    default_maintenance_hours: float = 24) -> AlarmEvaluation:
    horizon = pd.Timedelta(hours=horizon_hours)
    per_failure = []
    for f in failures:
        cands = alarms[(alarms["start"] >= f.start - horizon) & (alarms["start"] <= f.end)]
        if len(cands):
            first = cands["start"].min()
            lead = (f.start - first) / pd.Timedelta(hours=1)
            per_failure.append({"id": f.id, "type": f.type, "warned": True,
                                "first_alarm": first, "lead_time_hours": float(lead)})
        else:
            per_failure.append({"id": f.id, "type": f.type, "warned": False,
                                "first_alarm": None, "lead_time_hours": None})

    intervals = excluded_intervals(failures, horizon_hours, default_maintenance_hours)
    false_starts = [s for s in alarms["start"] if not _in_any(s, intervals)]

    idx = pd.DatetimeIndex(data_index)
    counted = _counted_mask(idx, intervals)
    in_alarm = np.zeros(len(idx), dtype=bool)
    for s, e in zip(alarms["start"], alarms["end"]):
        in_alarm |= (idx >= s) & (idx <= e)

    return AlarmEvaluation(
        per_failure=per_failure,
        false_alarms=len(false_starts),
        counted_minutes=int(counted.sum()),
        alarm_minutes=int((in_alarm & counted).sum()),
        false_alarm_starts=list(false_starts),
    )


def bootstrap_false_alarms_per_week(alarms: pd.DataFrame, failures: Sequence[Failure],
                                    data_index: pd.DatetimeIndex, n_boot: int = 2000,
                                    seed: int = 42, horizon_hours: float = 48,
                                    default_maintenance_hours: float = 24,
                                    min_days_per_week: float = 3.0,
                                    level: float = 0.95) -> tuple[float, float]:
    """Percentile interval of false alarms per week, resampling calendar (ISO) weeks."""
    intervals = excluded_intervals(failures, horizon_hours, default_maintenance_hours)
    idx = pd.DatetimeIndex(data_index)
    counted = _counted_mask(idx, intervals)
    week_key = idx.to_period("W-SUN")
    minutes_per_week = pd.Series(counted.astype(int), index=week_key).groupby(level=0).sum()

    false_starts = [s for s in alarms["start"] if not _in_any(s, intervals)]
    fa_per_week = pd.Series(1, index=pd.DatetimeIndex(false_starts).to_period("W-SUN")) \
        .groupby(level=0).sum() if false_starts else pd.Series(dtype=int)

    keep = minutes_per_week[minutes_per_week >= min_days_per_week * 24 * 60]
    if keep.empty:
        return (math.nan, math.nan)
    mins = keep.to_numpy(dtype=float)
    fas = fa_per_week.reindex(keep.index, fill_value=0).to_numpy(dtype=float)

    rng = np.random.default_rng(seed)
    picks = rng.integers(0, len(keep), size=(n_boot, len(keep)))
    rates = fas[picks].sum(axis=1) / (mins[picks].sum(axis=1) / WEEK_MINUTES)
    alpha = (1 - level) / 2
    return (float(np.quantile(rates, alpha)), float(np.quantile(rates, 1 - alpha)))


def choose_threshold(scores: pd.Series, failures: Sequence[Failure], rule: AlarmRule = AlarmRule(),
                     target_per_week: float = 1.0, horizon_hours: float = 48,
                     default_maintenance_hours: float = 24, grid_size: int = 400) -> float:
    """Lowest threshold on a quantile grid that gives at most `target_per_week` false alarms.

    Only minutes outside the failures' excluded intervals are used. If no grid value meets
    the target, the highest score plus 1% of its magnitude is returned.
    """
    s = scores.dropna().sort_index()
    intervals = excluded_intervals(failures, horizon_hours, default_maintenance_hours)
    s = s[_counted_mask(s.index, intervals)]
    qs = np.unique(np.quantile(s.to_numpy(), np.linspace(0.5, 1.0, grid_size)))

    def ok(thr: float) -> bool:
        a = alarms_from_scores(s, thr, rule)
        r = evaluate_alarms(a, [], s.index, horizon_hours, default_maintenance_hours)
        return r.false_alarms_per_week <= target_per_week

    # False alarms fall (not strictly monotonically) as the threshold rises: binary search
    # for the first passing grid point, then step down while lower points still pass.
    lo, hi = 0, len(qs) - 1
    if not ok(qs[hi]):
        top = float(s.max())
        return top + abs(top) * 0.01 + 1e-9
    while lo < hi:
        mid = (lo + hi) // 2
        if ok(qs[mid]):
            hi = mid
        else:
            lo = mid + 1
    return float(qs[lo])
