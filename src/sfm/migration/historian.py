"""The simulated on-premises historian (TimescaleDB) and the migration run.

seed     loads the compressor's history before go-live into a TimescaleDB hypertable, on the
         plant's clock (replay time), with values stored at three decimals as a historian would
migrate  incremental extraction into the landing area, then per-day reconciliation and a
         migration report

Run:
  python -m sfm.migration.historian seed --go-live 2026-12-01T00:00:00Z
  python -m sfm.migration.historian migrate --target data/work/volume
"""

from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path

import pandas as pd

from sfm.common.signals import ALL_SIGNALS
from sfm.migration.core import ParquetTarget, extract_incremental, reconcile

ROOT = Path(__file__).resolve().parents[3]
DSN = os.environ.get("SFM_HISTORIAN_DSN", "postgresql://historian:historian@localhost:5432/historian")
TABLE = "apu_samples"
GO_LIVE_DATASET = pd.Timestamp("2020-05-01")


def _cols() -> str:
    return ", ".join(f'"{s.lower()}"' for s in ALL_SIGNALS)


class PostgresSource:
    def __init__(self, dsn: str = DSN):
        import psycopg

        self.con = psycopg.connect(dsn, autocommit=True)

    def fetch(self, after, upper, limit):
        where, params = [], []
        if after is not None:
            where.append("ts > %s")
            params.append(after.to_pydatetime())
        if upper is not None:
            where.append("ts <= %s")
            params.append(upper.to_pydatetime())
        sql = f"SELECT ts, {_cols()} FROM {TABLE}"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY ts LIMIT %s"
        params.append(limit)
        out = []
        for row in self.con.execute(sql, params).fetchall():
            r = {"ts": pd.Timestamp(row[0]).tz_convert("UTC")}
            for s, v in zip(ALL_SIGNALS, row[1:]):
                r[s] = float(v)
            out.append(r)
        return out

    def stats_by_day(self):
        """Per-day stats computed inside the database with the same canonical text and hash."""
        fmt = " || '|' || ".join(
            f"CASE WHEN to_char(\"{s.lower()}\", 'FM999990.000') = '-0.000' THEN '0.000' "
            f"ELSE to_char(\"{s.lower()}\", 'FM999990.000') END" for s in ALL_SIGNALS)
        sql = f"""
            WITH c AS (
              SELECT ts,
                     to_char(ts AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS') || '|' || {fmt} AS txt
              FROM {TABLE}
            )
            SELECT to_char(ts AT TIME ZONE 'UTC', 'YYYY-MM-DD') AS day, COUNT(*),
                   MIN(ts), MAX(ts),
                   SUM(('x' || substr(md5(txt), 1, 8))::bit(32)::bigint) % (1::bigint << 32)
            FROM c GROUP BY 1 ORDER BY 1"""
        return {d: {"rows": int(n), "first": pd.Timestamp(a).tz_convert("UTC").isoformat(),
                    "last": pd.Timestamp(b).tz_convert("UTC").isoformat(), "checksum": int(h)}
                for d, n, a, b, h in self.con.execute(sql).fetchall()}


def seed(dsn: str, go_live: pd.Timestamp, raw_csv: Path, start: str = "2020-02-01") -> int:
    import psycopg

    df = pd.read_csv(raw_csv)
    df = df.drop(columns=[c for c in df.columns if c.startswith("Unnamed")])
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df = df[(df["timestamp"] >= start) & (df["timestamp"] < GO_LIVE_DATASET)]
    offset = go_live - GO_LIVE_DATASET.tz_localize("UTC")
    df["ts"] = df["timestamp"].dt.tz_localize("UTC") + offset
    cols = ", ".join(f'"{s.lower()}" NUMERIC(9,3) NOT NULL' for s in ALL_SIGNALS)
    with psycopg.connect(dsn, autocommit=True) as con:
        con.execute("CREATE EXTENSION IF NOT EXISTS timescaledb")
        con.execute(f"DROP TABLE IF EXISTS {TABLE}")
        con.execute(f"CREATE TABLE {TABLE} (ts TIMESTAMPTZ NOT NULL, {cols}, PRIMARY KEY (ts))")
        con.execute(f"SELECT create_hypertable('{TABLE}', 'ts', chunk_time_interval => INTERVAL '7 days')")
        buf = io.StringIO()
        out = df[["ts"] + ALL_SIGNALS].copy()
        out["ts"] = out["ts"].dt.strftime("%Y-%m-%d %H:%M:%S+00")
        for s in ALL_SIGNALS:
            out[s] = out[s].map(lambda v: f"{v:.3f}")
        out.to_csv(buf, index=False, header=False)
        buf.seek(0)
        with con.execute("SELECT 1").copy(f"COPY {TABLE} (ts, {_cols()}) FROM STDIN WITH (FORMAT csv)") as cp:
            while chunk := buf.read(1 << 20):
                cp.write(chunk)
        n = con.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0]
    return n


def migrate(dsn: str, target_root: Path, report_dir: Path, chunk: int = 50_000) -> dict:
    src = PostgresSource(dsn)
    tgt = ParquetTarget(target_root)
    ext = extract_incremental(src, tgt, chunk=chunk)
    rec = reconcile(src, tgt)
    report = {"extraction": ext, "reconciliation": {k: v for k, v in rec.items() if k != "days"},
              "days_total": len(rec["days"]),
              "days_matching": sum(1 for d in rec["days"] if d["match"]),
              "days": rec["days"]}
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "migration_report.json").write_text(json.dumps(report, indent=1) + "\n",
                                                      encoding="utf-8")
    return report


def main() -> None:
    p = argparse.ArgumentParser(description="Historian seed and migration")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("seed")
    s.add_argument("--go-live", required=True)
    s.add_argument("--raw", default=str(ROOT / "data" / "raw" / "metropt3" / "extracted" /
                                        "MetroPT3(AirCompressor).csv"))
    s.add_argument("--start", default="2020-02-01")
    m = sub.add_parser("migrate")
    m.add_argument("--target", default=str(ROOT / "data" / "work" / "volume"))
    m.add_argument("--report-dir", default=str(ROOT / "results" / "migration"))
    a = p.parse_args()
    if a.cmd == "seed":
        g = pd.Timestamp(a.go_live)
        g = g.tz_localize("UTC") if g.tzinfo is None else g.tz_convert("UTC")
        print("seeded rows:", seed(DSN, g, Path(a.raw), a.start))
    else:
        r = migrate(DSN, Path(a.target), Path(a.report_dir))
        print(json.dumps({k: v for k, v in r.items() if k != "days"}, indent=1))


if __name__ == "__main__":
    main()
