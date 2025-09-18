"""Offline aggregation must equal the gateway's per-minute aggregation."""

from pathlib import Path

import pandas as pd
import pytest

from sfm.common.signals import ANALOG, DIGITAL, SHORT
from sfm.edge.core import aggregate_minute
from sfm.ml.offline import aggregate, load_metropt3

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "metropt3_sample.csv"


def test_offline_equals_gateway_on_fixture():
    raw = load_metropt3(FIXTURE)
    off = aggregate(raw).set_index("dataset_minute")
    raw["minute"] = raw["timestamp"].dt.floor("min")
    prev = None
    checked = 0
    for minute, g in raw.groupby("minute", sort=True):
        rows = [dict(r, ts=r["timestamp"]) for r in g.to_dict("records")]
        msg = aggregate_minute(rows, pd.Timestamp(minute).tz_localize("UTC"), minute, 1,
                               previous=prev)
        prev = {k: rows[-1][k] for k in DIGITAL}
        o = off.loc[minute]
        assert msg["n"] == o["samples"]
        for s in ANALOG:
            k = SHORT[s]
            # min, max and last are exact; the mean may differ by one rounding unit because
            # the two paths sum in a different order
            assert msg["a"][k][1:] == pytest.approx(
                [o[f"{k}_min"], o[f"{k}_max"], o[f"{k}_last"]], abs=1e-9)
            assert msg["a"][k][0] == pytest.approx(o[f"{k}_mean"], abs=1.0001e-3)
        for s in DIGITAL:
            k = SHORT[s]
            assert msg["d"][k][0] == pytest.approx(o[f"{k}_on_share"], abs=1.0001e-3)
            if minute != off.index[0]:
                assert msg["d"][k][1] == o[f"{k}_changes"]
        checked += 1
    assert checked == len(off) == 360
