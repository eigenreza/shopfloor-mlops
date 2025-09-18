"""Generated SQL: committed pipeline file is current; historian SQL runs and matches offline."""

from pathlib import Path

import duckdb
import pytest

from sfm.lakehouse.pipeline_sql import historian_minutes_select, render
from sfm.ml.offline import aggregate, load_metropt3

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "metropt3_sample.csv"


def test_committed_pipeline_sql_is_generated_output():
    committed = (ROOT / "databricks" / "pipelines" / "telemetry.sql").read_text(encoding="utf-8")
    assert committed.replace("\r\n", "\n") == render(), \
        "run: python -m sfm.lakehouse.pipeline_sql > databricks/pipelines/telemetry.sql"


def test_historian_minutes_match_offline_aggregation():
    raw = load_metropt3(FIXTURE).rename(columns={"timestamp": "ts"})
    con = duckdb.connect()
    con.register("hist", raw)
    got = con.execute(historian_minutes_select("hist", "duckdb") + " ORDER BY minute_utc").df()
    ref = aggregate(load_metropt3(FIXTURE))
    assert len(got) == len(ref)
    for c in ["tp2_mean", "tp3_max", "oil_last", "cur_min", "comp_on_share"]:
        assert got[c].to_numpy() == pytest.approx(ref[c].to_numpy(), abs=1.0001e-3)
    # the first minute has no previous sample in both paths
    assert (got["dve_changes"].to_numpy()[1:] == ref["dve_changes"].to_numpy()[1:]).all()
