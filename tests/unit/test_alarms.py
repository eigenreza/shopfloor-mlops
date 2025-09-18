"""Alarm rule and alarm evaluation, checked on hand-made minute series."""

import numpy as np
import pandas as pd
import pytest

from sfm.ml.alarms import (
    AlarmRule,
    Failure,
    alarms_from_scores,
    bootstrap_false_alarms_per_week,
    choose_threshold,
    evaluate_alarms,
    excluded_intervals,
)

T0 = pd.Timestamp("2020-05-01 00:00")


def minutes(n, start=T0):
    return pd.date_range(start, periods=n, freq="min")


def series(values, start=T0):
    return pd.Series(np.asarray(values, dtype=float), index=minutes(len(values), start))


RULE = AlarmRule(persistence=10, quiet=60, max_gap=60)


# ---------- alarm rule ----------


def test_no_alarm_below_persistence():
    s = series([0] * 20 + [5] * 9 + [0] * 100)
    assert alarms_from_scores(s, 1.0, RULE).empty


def test_alarm_starts_at_tenth_minute_above():
    s = series([0] * 20 + [5] * 10 + [0] * 100)
    a = alarms_from_scores(s, 1.0, RULE)
    assert len(a) == 1
    assert a.iloc[0]["start"] == T0 + pd.Timedelta(minutes=29)


def test_score_equal_to_threshold_is_not_above():
    s = series([0] * 5 + [1.0] * 30 + [0] * 100)
    assert alarms_from_scores(s, 1.0, RULE).empty


def test_alarm_clears_after_quiet_period_and_end_is_last_minute_above():
    s = series([5] * 15 + [0] * 70)
    a = alarms_from_scores(s, 1.0, RULE)
    assert len(a) == 1
    assert a.iloc[0]["end"] == T0 + pd.Timedelta(minutes=14)


def test_short_dip_does_not_split_alarm():
    s = series([5] * 15 + [0] * 30 + [5] * 15 + [0] * 70)
    a = alarms_from_scores(s, 1.0, RULE)
    assert len(a) == 1
    assert a.iloc[0]["end"] == T0 + pd.Timedelta(minutes=59)


def test_long_dip_splits_alarm_and_new_alarm_needs_persistence_again():
    s = series([5] * 15 + [0] * 60 + [5] * 9 + [0] * 70 + [5] * 10 + [0] * 70)
    a = alarms_from_scores(s, 1.0, RULE)
    assert len(a) == 2
    assert a.iloc[1]["start"] == T0 + pd.Timedelta(minutes=15 + 60 + 9 + 70 + 9)


def test_missing_minutes_do_not_extend_or_clear_but_long_gap_ends_alarm():
    above = series([5] * 15)
    after_short_gap = series([5] * 5 + [0] * 70, start=T0 + pd.Timedelta(minutes=15 + 30))
    s = pd.concat([above, after_short_gap])
    a = alarms_from_scores(s, 1.0, RULE)
    assert len(a) == 1
    assert a.iloc[0]["end"] == T0 + pd.Timedelta(minutes=49)

    after_long_gap = series([5] * 5 + [0] * 70, start=T0 + pd.Timedelta(minutes=15 + 61))
    s2 = pd.concat([above, after_long_gap])
    a2 = alarms_from_scores(s2, 1.0, RULE)
    assert len(a2) == 1
    assert a2.iloc[0]["end"] == T0 + pd.Timedelta(minutes=14)


def test_persistence_counter_resets_across_long_gap():
    s = pd.concat([series([5] * 6), series([5] * 6, start=T0 + pd.Timedelta(minutes=6 + 61))])
    assert alarms_from_scores(s, 1.0, RULE).empty


# ---------- exclusions and evaluation ----------


F = Failure(
    id="f",
    start=pd.Timestamp("2020-05-10 12:00"),
    end=pd.Timestamp("2020-05-10 18:00"),
    type="air_leak",
    maintenance=pd.Timestamp("2020-05-11 06:00"),
)


def test_excluded_interval_covers_horizon_window_and_maintenance():
    iv = excluded_intervals([F], horizon_hours=48, default_maintenance_hours=24)
    assert iv == [(pd.Timestamp("2020-05-08 12:00"), pd.Timestamp("2020-05-11 06:00"))]


def test_excluded_interval_uses_default_when_no_maintenance():
    f = Failure(F.id, F.start, F.end, F.type, None)
    iv = excluded_intervals([f], horizon_hours=48, default_maintenance_hours=24)
    assert iv[0][1] == pd.Timestamp("2020-05-11 18:00")


def _alarms(*starts, dur_min=30):
    rows = [{"start": pd.Timestamp(s), "end": pd.Timestamp(s) + pd.Timedelta(minutes=dur_min)}
            for s in starts]
    return pd.DataFrame(rows, columns=["start", "end"])


def _two_weeks_index():
    return pd.date_range("2020-05-01", "2020-05-14 23:59", freq="min")


def test_warned_with_positive_lead_time():
    alarms = _alarms("2020-05-09 12:00", "2020-05-10 13:00")
    r = evaluate_alarms(alarms, [F], _two_weeks_index(), horizon_hours=48)
    pf = r.per_failure[0]
    assert pf["warned"] is True
    assert pf["lead_time_hours"] == pytest.approx(24.0)
    assert r.false_alarms == 0


def test_alarm_only_during_window_gives_negative_lead_time():
    alarms = _alarms("2020-05-10 14:00")
    r = evaluate_alarms(alarms, [F], _two_weeks_index(), horizon_hours=48)
    assert r.per_failure[0]["warned"] is True
    assert r.per_failure[0]["lead_time_hours"] == pytest.approx(-2.0)


def test_alarm_before_horizon_is_false_and_failure_unwarned():
    alarms = _alarms("2020-05-08 11:00")
    r = evaluate_alarms(alarms, [F], _two_weeks_index(), horizon_hours=48)
    assert r.per_failure[0]["warned"] is False
    assert r.per_failure[0]["lead_time_hours"] is None
    assert r.false_alarms == 1


def test_alarm_in_maintenance_period_is_not_false():
    alarms = _alarms("2020-05-11 03:00")
    r = evaluate_alarms(alarms, [F], _two_weeks_index(), horizon_hours=48)
    assert r.false_alarms == 0
    assert r.per_failure[0]["warned"] is False


def test_false_alarms_per_week_uses_counted_time_only():
    idx = _two_weeks_index()
    alarms = _alarms("2020-05-02 00:00", "2020-05-03 00:00", "2020-05-13 00:00")
    r = evaluate_alarms(alarms, [F], idx, horizon_hours=48)
    excluded_minutes = (pd.Timestamp("2020-05-11 06:00") - pd.Timestamp("2020-05-08 12:00")) / \
        pd.Timedelta(minutes=1) + 1
    counted_weeks = (len(idx) - excluded_minutes) / (7 * 24 * 60)
    assert r.false_alarms == 3
    assert r.counted_weeks == pytest.approx(counted_weeks, rel=1e-6)
    assert r.false_alarms_per_week == pytest.approx(3 / counted_weeks)


def test_alarm_minutes_and_share_in_alarm():
    idx = _two_weeks_index()
    alarms = _alarms("2020-05-02 00:00", dur_min=59)  # 60 minutes inclusive
    r = evaluate_alarms(alarms, [F], idx, horizon_hours=48)
    assert r.alarm_minutes == 60
    assert r.share_in_alarm == pytest.approx(60 / (r.counted_weeks * 7 * 24 * 60))


def test_summary_is_k_of_n_and_median_lead_time():
    f2 = Failure("g", pd.Timestamp("2020-05-13 12:00"), pd.Timestamp("2020-05-13 13:00"),
                 "air_leak", None)
    alarms = _alarms("2020-05-10 06:00")
    r = evaluate_alarms(alarms, [F, f2], _two_weeks_index(), horizon_hours=48)
    assert r.warned == 1
    assert r.n_failures == 2
    assert r.warned_text == "1 of 2"
    assert r.median_lead_time_hours == pytest.approx(6.0)


# ---------- bootstrap and threshold ----------


def test_bootstrap_interval_contains_point_estimate_and_is_reproducible():
    idx = pd.date_range("2020-05-04", periods=8 * 7 * 24 * 60, freq="min")
    starts = [pd.Timestamp("2020-05-04") + pd.Timedelta(days=d, hours=3) for d in range(0, 56, 4)]
    alarms = _alarms(*starts)
    lo1, hi1 = bootstrap_false_alarms_per_week(alarms, [], idx, n_boot=500, seed=42)
    lo2, hi2 = bootstrap_false_alarms_per_week(alarms, [], idx, n_boot=500, seed=42)
    point = len(starts) / 8
    assert (lo1, hi1) == (lo2, hi2)
    assert lo1 <= point <= hi1


def test_choose_threshold_meets_target_and_is_lowest_on_grid():
    rng = np.random.default_rng(0)
    idx = pd.date_range("2020-04-01", periods=4 * 7 * 24 * 60, freq="min")
    s = pd.Series(rng.normal(0, 1, len(idx)), index=idx)
    # inject 8 sustained bumps of different heights
    for k, h in enumerate([3, 3.5, 4, 4.5, 5, 5.5, 6, 6.5]):
        st = k * 3 * 24 * 60 + 600
        s.iloc[st:st + 20] = h
    thr = choose_threshold(s, [], RULE, target_per_week=1.0)
    r = evaluate_alarms(alarms_from_scores(s, thr, RULE), [], idx, horizon_hours=48)
    assert r.false_alarms_per_week <= 1.0
    r_lower = evaluate_alarms(alarms_from_scores(s, thr * 0.97, RULE), [], idx, horizon_hours=48)
    assert r_lower.false_alarms_per_week > 1.0 or thr * 0.97 < s.quantile(0.5)
