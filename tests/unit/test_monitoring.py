"""Drift (PSI), service-level objectives and error budgets, promotion and rollback rules."""

import numpy as np
import pytest

from sfm.monitoring.drift import drift_level, psi
from sfm.monitoring.promotion import AliasLog, decide_promotion
from sfm.monitoring.slo import Slo, evaluate_slo

# ---------- drift ----------

def test_psi_is_near_zero_for_same_distribution():
    rng = np.random.default_rng(0)
    a, b = rng.normal(size=20000), rng.normal(size=20000)
    assert psi(a, b) < 0.01


def test_psi_grows_with_shift_and_levels_are_named():
    rng = np.random.default_rng(0)
    a = rng.normal(size=20000)
    small, large = psi(a, rng.normal(0.2, 1, 20000)), psi(a, rng.normal(1.0, 1, 20000))
    assert small < large
    assert drift_level(0.05) == "stable"
    assert drift_level(0.15) == "moderate shift"
    assert drift_level(0.4) == "large shift"


def test_psi_handles_constant_reference_and_empty_bins():
    assert psi(np.zeros(100), np.zeros(100)) == pytest.approx(0.0, abs=1e-6)
    assert psi(np.zeros(100), np.ones(100)) > 0.25


# ---------- SLOs ----------

def test_slo_met_with_budget_left():
    slo = Slo("Data delay", target=0.95, description="hours with delay under 90 minutes")
    r = evaluate_slo(slo, good=97, total=100)
    assert r["achieved"] == pytest.approx(0.97)
    assert r["met"] is True
    # budget is 5 bad hours in 100; 3 used
    assert r["budget_left"] == pytest.approx(0.4)


def test_slo_budget_spent():
    r = evaluate_slo(Slo("Runs", 0.98, "runs that succeed"), good=95, total=100)
    assert r["met"] is False
    assert r["budget_left"] == 0.0
    assert r["budget_spent"] is True


def test_slo_with_no_data_says_so():
    r = evaluate_slo(Slo("Runs", 0.98, "runs that succeed"), good=0, total=0)
    assert r["achieved"] is None and r["met"] is None


# ---------- promotion and rollback ----------

def test_promote_only_if_no_worse_on_both():
    champ = {"false_alarms_per_week": 0.6, "failures_warned": 2}
    assert decide_promotion(champ, {"false_alarms_per_week": 0.5, "failures_warned": 2})["promote"]
    assert not decide_promotion(champ, {"false_alarms_per_week": 0.7, "failures_warned": 3})["promote"]
    assert not decide_promotion(champ, {"false_alarms_per_week": 0.4, "failures_warned": 1})["promote"]
    d = decide_promotion(champ, {"false_alarms_per_week": 0.6, "failures_warned": 2})
    assert d["promote"] and "no worse" in d["reason"]


def test_promotion_without_labels_keeps_champion():
    d = decide_promotion({"false_alarms_per_week": 0.6, "failures_warned": None},
                         {"false_alarms_per_week": 0.1, "failures_warned": None})
    assert not d["promote"]
    assert "no failures reported" in d["reason"]


def test_alias_rollback_moves_back_to_previous_version(tmp_path):
    log = AliasLog(tmp_path / "aliases.json")
    log.set("maintenance_model", "champion", 1, reason="initial")
    log.set("maintenance_model", "champion", 2, reason="promotion")
    assert log.current("maintenance_model", "champion") == 2
    v = log.rollback("maintenance_model", "champion", reason="drill")
    assert v == 1
    assert log.current("maintenance_model", "champion") == 1
    hist = log.history("maintenance_model", "champion")
    assert [h["version"] for h in hist] == [1, 2, 1]
    assert hist[-1]["reason"] == "drill"


def test_rollback_without_history_fails(tmp_path):
    log = AliasLog(tmp_path / "aliases.json")
    log.set("m", "champion", 1, reason="initial")
    with pytest.raises(ValueError):
        log.rollback("m", "champion", reason="nothing to go back to")


def test_delivery_timing_shows_an_outage():
    from sfm.monitoring.slo import delivery_timing, hourly_delay

    def run(start, end, newest, status="succeeded"):
        return {"start": start, "end": end, "status": status, "newest_silver_minute": newest}

    runs = [run("2026-01-01T10:00:00Z", "2026-01-01T10:00:20Z", "2026-01-01T09:59:00"),
            run("2026-01-01T10:15:00Z", "2026-01-01T10:15:20Z", "2026-01-01T09:59:00"),  # link down
            run("2026-01-01T10:30:00Z", "2026-01-01T10:30:20Z", "2026-01-01T09:59:00"),  # link down
            {"start": "2026-01-01T10:45:00Z", "status": "skipped"},
            run("2026-01-01T11:00:00Z", "2026-01-01T11:00:20Z", "2026-01-01T10:59:00")]
    t = delivery_timing(runs)
    assert [x["delay_minutes"] for x in t] == [None, None, None, None, 60.3]
    assert [x["freshness_minutes"] for x in t] == [1.3, 16.3, 31.3, None, 1.3]
    h = hourly_delay(runs)
    assert max(h.values()) == 60.3 and len(h) == 2
