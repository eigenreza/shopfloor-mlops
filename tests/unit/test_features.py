"""Feature SQL against an independent pandas reference (training/scoring parity)."""

from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest

from sfm.features.sql import ANALOG_KEYS, WINDOWS, feature_names, features_select
from sfm.ml.offline import aggregate, load_metropt3

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "metropt3_sample.csv"


@pytest.fixture(scope="module")
def silver():
    s = aggregate(load_metropt3(FIXTURE))
    s["device"] = "apu-01"
    # punch a 20-minute hole so time-range windows are exercised
    s = s[~s["dataset_minute"].between("2020-03-01 08:00", "2020-03-01 08:19")]
    return s.reset_index(drop=True)


@pytest.fixture(scope="module")
def sql_features(silver):
    con = duckdb.connect()
    con.register("silver", silver)
    f = con.execute(features_select("silver", ts="dataset_minute") + " ORDER BY dataset_minute").df()
    con.close()
    return f.set_index("dataset_minute")


def _reference(silver: pd.DataFrame, w: int) -> pd.DataFrame:
    s = silver.set_index("dataset_minute").sort_index()
    r = s.rolling(f"{w}min", closed="right")
    out = pd.DataFrame(index=s.index)
    for k in ANALOG_KEYS:
        out[f"{k}_mean_{w}"] = r[f"{k}_mean"].mean()
        out[f"{k}_std_{w}"] = r[f"{k}_mean"].std().fillna(0)
        out[f"{k}_min_{w}"] = r[f"{k}_min"].min()
        out[f"{k}_max_{w}"] = r[f"{k}_max"].max()
    starts = r["dve_changes"].sum() / 2
    out[f"loaded_share_{w}"] = r["dve_on_share"].mean()
    out[f"load_starts_{w}"] = starts
    out[f"loaded_period_{w}"] = r["dve_on_share"].sum() / np.maximum(starts, 0.5)
    out[f"coverage_{w}"] = r["dve_on_share"].count()
    return out


def test_all_features_present(sql_features):
    assert set(feature_names()) <= set(sql_features.columns)
    assert len(feature_names()) == len(set(feature_names()))


@pytest.mark.parametrize("w", WINDOWS)
def test_sql_matches_pandas_reference(silver, sql_features, w):
    ref = _reference(silver, w)
    got = sql_features[ref.columns]
    pd.testing.assert_frame_equal(got.astype(float), ref.astype(float), check_names=False,
                                  atol=1e-9, rtol=1e-9)


def test_slope_of_a_straight_line(silver):
    s = silver.copy()
    s["oil_mean"] = np.arange(len(s), dtype=float) * 0.0 + \
        (s["dataset_minute"] - s["dataset_minute"].min()).dt.total_seconds() / 60 * 0.25
    con = duckdb.connect()
    con.register("silver", s)
    f = con.execute(features_select("silver", ts="dataset_minute")).df()
    assert f["oil_slope_60"].iloc[100:].to_numpy() == pytest.approx(0.25)


def test_window_after_gap_only_counts_minutes_in_range(sql_features):
    after = sql_features.loc[pd.Timestamp("2020-03-01 08:25")]
    assert after["coverage_15"] == 6  # 08:20 to 08:25


def test_committed_dbt_feature_model_is_generated_output():
    from sfm.features.sql import dbt_model

    root = Path(__file__).resolve().parents[2]
    committed = (root / "dbt" / "models" / "gold" / "gold_features.sql").read_text(encoding="utf-8")
    assert committed.replace("\r\n", "\n") == dbt_model(), \
        "run: python -m sfm.features.sql > dbt/models/gold/gold_features.sql"
