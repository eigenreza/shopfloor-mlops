"""Historian migration: incremental watermark extraction and per-day reconciliation."""

import pandas as pd

from sfm.common.signals import ALL_SIGNALS
from sfm.migration.core import (
    MemorySource,
    ParquetTarget,
    canonical_row,
    extract_incremental,
    reconcile,
    row_hash,
)


def rows(start="2026-10-01 23:58:00", n=30, step_s=10):
    t0 = pd.Timestamp(start, tz="UTC")
    out = []
    for i in range(n):
        r = {"ts": t0 + pd.Timedelta(seconds=step_s * i)}
        for j, s in enumerate(ALL_SIGNALS):
            r[s] = round(0.001 * i + j, 3)
        out.append(r)
    return out


def test_canonical_row_is_stable_and_order_of_keys_does_not_matter():
    r = rows(n=1)[0]
    shuffled = dict(reversed(list(r.items())))
    assert canonical_row(r) == canonical_row(shuffled)
    assert canonical_row(r).startswith("2026-10-01T23:58:00|")
    assert "|-0.000|" not in canonical_row({**r, "TP2": -0.0001})


def test_row_hash_is_32_bit():
    h = row_hash(rows(n=1)[0])
    assert 0 <= h < 2 ** 32


def test_incremental_extraction_moves_watermark_and_is_resumable(tmp_path):
    src = MemorySource(rows(n=30))
    tgt = ParquetTarget(tmp_path)
    r1 = extract_incremental(src, tgt, chunk=7, upper=pd.Timestamp("2026-10-02 00:00:30", tz="UTC"))
    assert r1["rows"] == 16  # 23:58:00 .. 00:00:30 inclusive at 10 s steps
    assert tgt.watermark() == pd.Timestamp("2026-10-02 00:00:30", tz="UTC")
    r2 = extract_incremental(src, tgt, chunk=7)
    assert r2["rows"] == 14
    r3 = extract_incremental(src, tgt, chunk=7)
    assert r3["rows"] == 0
    assert len(tgt.read_all()) == 30


def test_rows_arriving_late_at_the_watermark_are_not_lost(tmp_path):
    data = rows(n=10)
    src = MemorySource(data[:5])
    tgt = ParquetTarget(tmp_path)
    extract_incremental(src, tgt, chunk=100)
    src.rows.extend(data[5:])
    extract_incremental(src, tgt, chunk=100)
    assert len(tgt.read_all()) == 10


def test_reconciliation_passes_when_complete(tmp_path):
    src = MemorySource(rows(n=30))
    tgt = ParquetTarget(tmp_path)
    extract_incremental(src, tgt, chunk=8)
    rep = reconcile(src, tgt)
    assert rep["ok"]
    assert [d["day"] for d in rep["days"]] == ["2026-10-01", "2026-10-02"]
    assert all(d["match"] for d in rep["days"])
    assert rep["days"][0]["source_rows"] == 12


def test_reconciliation_flags_the_day_with_a_missing_or_changed_row(tmp_path):
    src = MemorySource(rows(n=30))
    tgt = ParquetTarget(tmp_path)
    extract_incremental(src, tgt, chunk=8)
    df = tgt.read_all()
    df = df.drop(index=df.index[-1])
    df.loc[df.index[0], "TP2"] = 99.0
    tgt.overwrite(df)
    rep = reconcile(src, tgt)
    assert not rep["ok"]
    by_day = {d["day"]: d for d in rep["days"]}
    assert not by_day["2026-10-01"]["match"] and by_day["2026-10-01"]["reason"] == "checksum"
    assert not by_day["2026-10-02"]["match"] and by_day["2026-10-02"]["reason"] == "row count"
