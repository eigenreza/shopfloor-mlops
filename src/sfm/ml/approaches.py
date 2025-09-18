"""The three predictive-maintenance approaches compared under the frozen rules.

- Rules: fixed normal bands per signal, as a maintenance team would set them.
- Anomaly model: isolation forest on window features, trained on normal data only.
- Early warning: gradient boosting on window features, trained to recognise the 48 hours
  before and during the one failure in the development period (exploratory).

Every approach turns a feature table into one score per minute; higher means less normal.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from sfm.features.sql import ANALOG_KEYS, feature_names

SEED = 42
RULE_SIGNALS = [f"{k}_mean" for k in ANALOG_KEYS]
RULE_DUTY = "loaded_share_60"

NAMES = {"rules": "Rules", "anomaly": "Anomaly model", "early": "Early warning"}


@dataclass
class RulesModel:
    """Score = largest band exceedance over all signals, in units of the band's width."""

    bands: dict[str, tuple[float, float]] = field(default_factory=dict)
    q: float = 0.005
    name: str = "rules"

    def fit(self, minutes: pd.DataFrame) -> RulesModel:
        for c in RULE_SIGNALS + [RULE_DUTY]:
            x = minutes[c].dropna()
            self.bands[c] = (float(x.quantile(self.q)), float(x.quantile(1 - self.q)))
        return self

    def contributions(self, minutes: pd.DataFrame) -> pd.DataFrame:
        out = {}
        for c, (lo, hi) in self.bands.items():
            width = max(hi - lo, 1e-6)
            x = minutes[c].to_numpy(dtype=float)
            out[c] = np.nan_to_num(np.maximum(np.maximum(lo - x, x - hi), 0) / width)
        return pd.DataFrame(out, index=minutes.index)

    def score(self, minutes: pd.DataFrame) -> np.ndarray:
        return self.contributions(minutes).max(axis=1).to_numpy()


@dataclass
class AnomalyModel:
    n_estimators: int = 300
    name: str = "anomaly"
    model: object = None
    medians: pd.Series | None = None

    def fit(self, feats: pd.DataFrame) -> AnomalyModel:
        from sklearn.ensemble import IsolationForest

        X = feats[feature_names()]
        self.medians = X.median()
        self.model = IsolationForest(n_estimators=self.n_estimators, random_state=SEED,
                                     max_samples=4096, n_jobs=-1)
        self.model.fit(X.fillna(self.medians).to_numpy(dtype=np.float32))
        return self

    def score(self, feats: pd.DataFrame) -> np.ndarray:
        X = feats[feature_names()].fillna(self.medians).to_numpy(dtype=np.float32)
        return -self.model.score_samples(X)


@dataclass
class EarlyWarningModel:
    name: str = "early"
    model: object = None
    params: dict = field(default_factory=lambda: dict(
        n_estimators=300, learning_rate=0.05, num_leaves=31, min_child_samples=200,
        subsample=0.8, subsample_freq=1, colsample_bytree=0.8, random_state=SEED,
        n_jobs=-1, verbose=-1))

    def fit(self, feats: pd.DataFrame, y: np.ndarray) -> EarlyWarningModel:
        import lightgbm as lgb

        self.model = lgb.LGBMClassifier(**self.params)
        self.model.fit(feats[feature_names()].to_numpy(dtype=np.float32), y)
        return self

    def score(self, feats: pd.DataFrame) -> np.ndarray:
        return self.model.predict_proba(feats[feature_names()].to_numpy(dtype=np.float32))[:, 1]

    def contributions(self, feats: pd.DataFrame) -> np.ndarray:
        return self.model.predict(feats[feature_names()].to_numpy(dtype=np.float32),
                                  pred_contrib=True)
