"""Scores of all three frozen approaches over each whole recording, for the site and reports.

This does not change any evaluation result: models and thresholds are the frozen ones and
the test numbers come from results/maintenance/test*.json. It produces per-minute scores and
alarms so the site can draw any period.

Run: python -m sfm.ml.full_scores
"""

from __future__ import annotations

import json

import joblib
import pandas as pd

from sfm.ml.alarms import AlarmRule, alarms_from_scores
from sfm.ml.maintenance_eval import MODELS, RESULTS, WORK, load_features

APPROACHES = ["rules", "anomaly", "early"]


def run() -> dict:
    frozen = json.loads((RESULTS / "frozen.json").read_text())
    out = {}
    for ds in ("metropt3", "metropt2"):
        feats = load_features(ds)
        frame = pd.DataFrame(index=feats.index)
        alarms = {}
        rules = None
        for name in APPROACHES:
            m = joblib.load(MODELS / f"{name}.joblib")
            frame[name] = m.score(feats)
            a = alarms_from_scores(frame[name], frozen["approaches"][name]["threshold"], AlarmRule())
            alarms[name] = a
            if name == "rules":
                rules = m
        contrib = rules.contributions(feats)
        p = WORK / "scores" / f"full_{ds}.parquet"
        p.parent.mkdir(parents=True, exist_ok=True)
        frame.to_parquet(p)
        contrib.astype("float32").to_parquet(WORK / "scores" / f"contrib_{ds}.parquet")
        for name, a in alarms.items():
            a.to_parquet(WORK / "scores" / f"alarms_{ds}_{name}.parquet")
        out[ds] = {n: len(a) for n, a in alarms.items()}
    return out


if __name__ == "__main__":
    print(run())
