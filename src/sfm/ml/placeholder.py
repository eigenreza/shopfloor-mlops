"""Placeholder health score used by the walking skeleton until a registered model replaces it.

Score per minute = largest robust z-score (distance from the median in units of the
interquartile range) over a few analog signal means. Higher means less normal.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

SIGNALS = ["tp2_mean", "tp3_mean", "res_mean", "oil_mean", "cur_mean"]


def score(silver: pd.DataFrame, reference: pd.DataFrame | None = None) -> pd.DataFrame:
    ref = silver if reference is None else reference
    z = []
    for c in SIGNALS:
        med = ref[c].median()
        iqr = ref[c].quantile(0.75) - ref[c].quantile(0.25)
        z.append(((silver[c] - med).abs() / (iqr if iqr > 0 else 1.0)).to_numpy())
    s = np.nanmax(np.vstack(z), axis=0)
    return pd.DataFrame({
        "device": silver["device"].to_numpy(),
        "minute_utc": silver["minute_utc"].to_numpy(),
        "dataset_minute": silver["dataset_minute"].to_numpy(),
        "cycle": silver["cycle"].to_numpy(),
        "score": s,
        "model": "placeholder",
        "model_version": "0",
    })
