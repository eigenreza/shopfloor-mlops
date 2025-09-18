"""Historian migration against a real TimescaleDB.

Needs a database: `docker compose up -d historian` (or set SFM_TEST_HISTORIAN_DSN). Skipped
otherwise. The test seeds the fixture into its own table name and drops it afterwards.
"""

import os
from pathlib import Path

import pandas as pd
import pytest

from sfm.migration import historian as h
from sfm.migration.core import ParquetTarget, extract_incremental, reconcile

DSN = os.environ.get("SFM_TEST_HISTORIAN_DSN",
                     "postgresql://historian:historian@127.0.0.1:25433/historian")
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "metropt3_sample.csv"


def _db_up() -> bool:
    try:
        import psycopg

        with psycopg.connect(DSN, connect_timeout=2):
            return True
    except Exception:
        return False


@pytest.fixture
def seeded(monkeypatch):
    monkeypatch.setattr(h, "TABLE", "apu_samples_test")
    monkeypatch.setattr(h, "GO_LIVE_DATASET", pd.Timestamp("2020-03-01 12:00"))
    n = h.seed(DSN, pd.Timestamp("2026-12-01", tz="UTC"), FIXTURE, start="2020-03-01")
    yield n
    import psycopg

    with psycopg.connect(DSN, autocommit=True) as con:
        con.execute("DROP TABLE IF EXISTS apu_samples_test")


@pytest.mark.integration
@pytest.mark.skipif(not _db_up(), reason="no historian database")
def test_migration_reconciles_and_detects_tampering(seeded, tmp_path):
    assert seeded == 2179
    src = h.PostgresSource(DSN)
    tgt = ParquetTarget(tmp_path)
    r = extract_incremental(src, tgt, chunk=500)
    assert r["rows"] == 2179 and r["files"] >= 5
    rep = reconcile(src, tgt)
    assert rep["ok"] and rep["source_rows"] == rep["target_rows"] == 2179

    df = tgt.read_all()
    df.loc[df.index[100], "Oil_temperature"] += 0.001
    tgt.overwrite(df)
    rep = reconcile(src, tgt)
    assert not rep["ok"]
    assert rep["days"][0]["reason"] == "checksum"
