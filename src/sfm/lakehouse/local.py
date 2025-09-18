"""Local lakehouse run with DuckDB: landing files to bronze, silver and a health score.

This mirrors the Databricks pipeline for dev and tests. Tables are stored as Parquet under
`<root>/tables/<name>/` so the publish step and the site read the same format as in the cloud.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import duckdb

from sfm.lakehouse.sql import silver_select

BRONZE_COLUMNS = ("{'v': 'INTEGER', 'k': 'VARCHAR', 'dev': 'VARCHAR', 'seq': 'BIGINT', "
                  "'t': 'VARCHAR', 'dt': 'VARCHAR', 'cyc': 'INTEGER', 'n': 'INTEGER', "
                  "'a': 'JSON', 'd': 'JSON'}")


def connect(root: Path) -> duckdb.DuckDBPyConnection:
    root.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(root / "lakehouse.duckdb"))


def build_bronze(con: duckdb.DuckDBPyConnection, volume: Path) -> int:
    pattern = (volume / "landing" / "telemetry" / "*" / "*.json").as_posix()
    if not list((volume / "landing" / "telemetry").glob("*/*.json")):
        con.execute("""CREATE OR REPLACE TABLE bronze_telemetry AS
            SELECT * FROM (SELECT NULL::INTEGER v, NULL::VARCHAR k, NULL::VARCHAR dev,
            NULL::BIGINT seq, NULL::VARCHAR t, NULL::VARCHAR dt, NULL::INTEGER cyc,
            NULL::INTEGER n, NULL::JSON a, NULL::JSON d, NULL::VARCHAR source_file,
            NULL::TIMESTAMP ingested_at) WHERE false""")
        return 0
    con.execute(f"""
        CREATE OR REPLACE TABLE bronze_telemetry AS
        SELECT v, k, dev, seq, t, dt, cyc, n, a, d,
               filename AS source_file, now()::TIMESTAMP AS ingested_at
        FROM read_json('{pattern}', format='newline_delimited', filename=true,
                       columns={BRONZE_COLUMNS})
    """)
    return con.execute("SELECT COUNT(*) FROM bronze_telemetry").fetchone()[0]


def build_silver(con: duckdb.DuckDBPyConnection) -> int:
    con.execute(f"CREATE OR REPLACE TABLE silver_telemetry AS {silver_select('bronze_telemetry')}")
    return con.execute("SELECT COUNT(*) FROM silver_telemetry").fetchone()[0]


def export(con: duckdb.DuckDBPyConnection, root: Path, table: str) -> Path:
    out = root / "tables" / table
    out.mkdir(parents=True, exist_ok=True)
    path = out / "part-0.parquet"
    con.execute(f"COPY {table} TO '{path.as_posix()}' (FORMAT PARQUET)")
    return path


def run(volume: Path, root: Path) -> dict:
    con = connect(root)
    nb = build_bronze(con, volume)
    ns = build_silver(con)
    export(con, root, "bronze_telemetry")
    export(con, root, "silver_telemetry")
    con.close()
    return {"bronze_rows": nb, "silver_rows": ns}


def main() -> None:
    p = argparse.ArgumentParser(description="Local lakehouse run")
    p.add_argument("--volume", default="data/work/volume")
    p.add_argument("--root", default="data/work/lakehouse")
    a = p.parse_args()
    print(run(Path(a.volume), Path(a.root)))


if __name__ == "__main__":
    main()
