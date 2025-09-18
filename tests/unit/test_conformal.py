"""Conformal threshold: finite-sample index, infeasible targets, coverage on synthetic scores."""

import numpy as np
import pytest

from sfm.inspection.conformal import (
    STRICTNESS,
    bootstrap_rate,
    conformal_threshold,
    strictness_thresholds,
    verdicts,
)


def test_index_uses_finite_sample_correction():
    scores = np.arange(1, 101, dtype=float)  # 1..100
    # alpha = 5%: ceil(101 * 0.95) = 96 -> 96th smallest = 96
    assert conformal_threshold(scores, 0.05).threshold == 96.0
    # alpha = 10%: ceil(101 * 0.90) = 91
    assert conformal_threshold(scores, 0.10).threshold == 91.0


def test_infeasible_target_is_reported_not_faked():
    scores = np.arange(90, dtype=float)
    r = conformal_threshold(scores, 0.01)
    assert r.threshold is None
    assert "at least 99" in r.reason


def test_order_of_input_does_not_matter():
    rng = np.random.default_rng(1)
    s = rng.normal(size=200)
    assert conformal_threshold(s, 0.05).threshold == conformal_threshold(rng.permutation(s), 0.05).threshold


@pytest.mark.parametrize("alpha", [0.01, 0.05, 0.10])
def test_marginal_false_reject_rate_is_at_most_alpha_on_exchangeable_scores(alpha):
    rng = np.random.default_rng(42)
    n_cal, n_test, reps = 150, 400, 400
    rates = []
    for _ in range(reps):
        cal = rng.gamma(2.0, size=n_cal)
        test = rng.gamma(2.0, size=n_test)
        t = conformal_threshold(cal, alpha).threshold
        rates.append(np.mean(test > t))
    assert np.mean(rates) <= alpha + 0.005


def test_strictness_settings_map_to_three_targets():
    assert [s.alpha for s in STRICTNESS] == [0.10, 0.05, 0.01]
    assert [s.key for s in STRICTNESS] == ["fewer_misses", "balanced", "fewer_false_rejects"]
    th = strictness_thresholds(np.arange(200, dtype=float))
    assert th["fewer_misses"]["threshold"] < th["balanced"]["threshold"] < th["fewer_false_rejects"]["threshold"]


def test_verdicts_with_review_band():
    th = {"fewer_misses": {"threshold": 1.0}, "balanced": {"threshold": 2.0},
          "fewer_false_rejects": {"threshold": 3.0}}
    # rejected exactly when above the setting's own threshold, as its promise counts
    v = verdicts(np.array([0.5, 1.5, 2.5, 3.5]), th, "balanced")
    assert v == ["good", "check", "defect", "defect"]
    v = verdicts(np.array([0.5, 1.5, 2.5, 3.5]), th, "fewer_misses")
    assert v == ["good", "defect", "defect", "defect"]
    v = verdicts(np.array([0.5, 1.5, 2.5, 3.5]), th, "fewer_false_rejects")
    assert v == ["good", "good", "check", "defect"]


def test_verdicts_when_strictest_setting_is_unavailable():
    th = {"fewer_misses": {"threshold": 1.0}, "balanced": {"threshold": 2.0},
          "fewer_false_rejects": {"threshold": None}}
    v = verdicts(np.array([0.5, 1.5, 2.5]), th, "balanced")
    assert v == ["good", "check", "defect"]


def test_bootstrap_rate_interval():
    flags = np.array([1] * 5 + [0] * 95)
    est, lo, hi = bootstrap_rate(flags, n_boot=1000, seed=42)
    assert est == 0.05
    assert lo <= 0.05 <= hi
    assert lo >= 0 and hi <= 0.15


def test_greedy_coreset_picks_spread_out_points():
    torch = pytest.importorskip("torch")  # training-only dependency, not installed in CI

    from sfm.inspection.patchcore import greedy_coreset

    pts = torch.tensor([[0.0, 0.0], [0.1, 0.0], [10.0, 0.0], [0.0, 10.0], [10.0, 10.0]])
    idx = set(greedy_coreset(pts, 4).tolist())
    assert {2, 3, 4} <= idx
    assert len(idx & {0, 1}) == 1
