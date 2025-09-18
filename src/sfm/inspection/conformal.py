"""Conformal threshold for the inspection model.

Given anomaly scores of n good calibration images (not used to build the model), the
threshold for a target false-reject rate alpha is the k-th smallest calibration score with
k = ceil((n + 1) * (1 - alpha)). For a new good image that is exchangeable with the
calibration images, the chance of a score above this threshold is at most alpha. If k > n,
no calibration score is high enough to promise alpha, and the setting is unavailable.

Three strictness settings map to three targets. "Check by hand" covers scores between the
chosen setting's threshold and the neighbouring one, so borderline parts go to a person.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Strictness:
    key: str
    label: str
    alpha: float


STRICTNESS = [
    Strictness("fewer_misses", "Fewer misses", 0.10),
    Strictness("balanced", "Balanced", 0.05),
    Strictness("fewer_false_rejects", "Fewer false rejects", 0.01),
]


@dataclass(frozen=True)
class ConformalResult:
    threshold: float | None
    k: int
    n: int
    alpha: float
    reason: str | None = None


def conformal_threshold(cal_scores: np.ndarray, alpha: float) -> ConformalResult:
    s = np.sort(np.asarray(cal_scores, dtype=float))
    n = len(s)
    k = math.ceil((n + 1) * (1 - alpha))
    if k > n:
        need = math.ceil(1 / alpha - 1)
        return ConformalResult(None, k, n, alpha,
                               f"needs at least {need} good calibration images, has {n}")
    return ConformalResult(float(s[k - 1]), k, n, alpha)


def strictness_thresholds(cal_scores: np.ndarray) -> dict:
    out = {}
    for st in STRICTNESS:
        r = conformal_threshold(cal_scores, st.alpha)
        out[st.key] = {"label": st.label, "alpha": st.alpha, "threshold": r.threshold,
                       "k": r.k, "n": r.n, "reason": r.reason}
    return out


def _available(th: dict) -> list[tuple[str, float]]:
    return [(st.key, th[st.key]["threshold"]) for st in STRICTNESS
            if th[st.key]["threshold"] is not None]


def review_band(th: dict, setting: str) -> tuple[float, float]:
    """(low, high): above high (the setting's own threshold) a part is rejected as a defect,
    which is what the setting's promise on good parts counts. Scores in (low, high], just under
    the threshold down to the next looser setting's threshold, go to 'check by hand'. The
    loosest setting has no looser neighbour, so it has no review band."""
    avail = _available(th)
    keys = [k for k, _ in avail]
    vals = dict(avail)
    i = keys.index(setting)
    t = vals[setting]
    return (vals[keys[i - 1]] if i > 0 else t), t


def verdicts(scores: np.ndarray, th: dict, setting: str) -> list[str]:
    lo, hi = review_band(th, setting)
    out = []
    for s in np.asarray(scores, dtype=float):
        if s > hi:
            out.append("defect")
        elif s > lo or (s > th[setting]["threshold"]):
            out.append("check")
        else:
            out.append("good")
    return out


def bootstrap_rate(flags: np.ndarray, n_boot: int = 2000, seed: int = 42,
                   level: float = 0.95) -> tuple[float, float, float]:
    f = np.asarray(flags, dtype=float)
    if len(f) == 0:
        return (math.nan, math.nan, math.nan)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(f), size=(n_boot, len(f)))
    rates = f[idx].mean(axis=1)
    a = (1 - level) / 2
    return (float(f.mean()), float(np.quantile(rates, a)), float(np.quantile(rates, 1 - a)))
