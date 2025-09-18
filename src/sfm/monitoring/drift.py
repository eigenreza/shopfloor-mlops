"""Population stability index (PSI): how far a recent distribution has moved from the
reference (training) distribution. Bins are the reference's deciles."""

from __future__ import annotations

import numpy as np

EPS = 1e-4


def psi(reference: np.ndarray, recent: np.ndarray, bins: int = 10) -> float:
    ref = np.asarray(reference, dtype=float)
    cur = np.asarray(recent, dtype=float)
    ref, cur = ref[~np.isnan(ref)], cur[~np.isnan(cur)]
    if len(ref) == 0 or len(cur) == 0:
        return float("nan")
    edges = np.unique(np.quantile(ref, np.linspace(0, 1, bins + 1)))
    if len(edges) < 2:  # constant reference: one bin for "equal", one for "different"
        same = np.isclose(cur, ref[0])
        p = np.array([1.0 - EPS, EPS])
        q = np.clip(np.array([same.mean(), 1 - same.mean()]), EPS, None)
        return float(np.sum((q - p) * np.log(q / p)))
    edges[0], edges[-1] = -np.inf, np.inf
    p = np.histogram(ref, edges)[0] / len(ref)
    q = np.histogram(cur, edges)[0] / len(cur)
    p, q = np.clip(p, EPS, None), np.clip(q, EPS, None)
    return float(np.sum((q - p) * np.log(q / p)))


def drift_level(value: float) -> str:
    if value != value:
        return "no data"
    if value < 0.1:
        return "stable"
    if value < 0.25:
        return "moderate shift"
    return "large shift"
