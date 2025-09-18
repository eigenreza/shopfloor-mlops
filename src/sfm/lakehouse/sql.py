"""SQL for the bronze-to-silver step, generated from the signal catalogue.

The same statement is produced for DuckDB (local runs and tests) and Spark SQL (the Lakeflow
pipeline on Databricks). The two differ only in the JSON extraction function and the epoch
function, so local tests exercise the transformation the pipeline runs.

Bronze keeps each message as it arrived; the analog block `a` and digital block `d` are kept
as JSON text. Silver is typed and flat (one row per device and minute), de-duplicated
(lowest sequence number wins) and marks the gap in minutes before each row.
"""

from __future__ import annotations

from sfm.common.signals import ANALOG, DIGITAL, SHORT

ANALOG_STATS = ["mean", "min", "max", "last"]
DIGITAL_STATS = ["on_share", "changes"]

SILVER_COLUMNS = (
    ["device", "minute_utc", "dataset_minute", "cycle", "samples", "seq"]
    + [f"{SHORT[s]}_{st}" for s in ANALOG for st in ANALOG_STATS]
    + [f"{SHORT[s]}_{st}" for s in DIGITAL for st in DIGITAL_STATS]
    + ["gap_minutes", "source_file", "ingested_at"]
)

_DIALECT = {
    "duckdb": {"json": "json_extract_string", "epoch": "epoch", "ts": "CAST({} AS TIMESTAMP)"},
    "spark": {"json": "get_json_object", "epoch": "unix_timestamp", "ts": "to_timestamp({})"},
}


def silver_select(source: str, dialect: str = "duckdb") -> str:
    d = _DIALECT[dialect]
    j, ts = d["json"], d["ts"]
    cols = []
    for s in ANALOG:
        k = SHORT[s]
        for i, st in enumerate(ANALOG_STATS):
            cols.append(f"CAST({j}(a, '$.{k}[{i}]') AS DOUBLE) AS {k}_{st}")
    for s in DIGITAL:
        k = SHORT[s]
        cols.append(f"CAST({j}(d, '$.{k}[0]') AS DOUBLE) AS {k}_on_share")
        cols.append(f"CAST({j}(d, '$.{k}[1]') AS INT) AS {k}_changes")
    minute = ts.format("replace(replace(t, 'T', ' '), 'Z', '')")
    dataset_minute = ts.format("replace(dt, 'T', ' ')")
    signal_cols = ",\n      ".join(cols)
    sig_names = ", ".join(
        [f"{SHORT[s]}_{st}" for s in ANALOG for st in ANALOG_STATS]
        + [f"{SHORT[s]}_{st}" for s in DIGITAL for st in DIGITAL_STATS])
    return f"""
WITH typed AS (
  SELECT
      dev AS device,
      {minute} AS minute_utc,
      {dataset_minute} AS dataset_minute,
      CAST(cyc AS INT) AS cycle,
      CAST(n AS INT) AS samples,
      CAST(seq AS BIGINT) AS seq,
      {signal_cols},
      source_file,
      ingested_at
  FROM {source}
  WHERE k = 'agg' AND v = 1
),
ranked AS (
  SELECT *, ROW_NUMBER() OVER (PARTITION BY device, minute_utc ORDER BY seq) AS rn
  FROM typed
),
dedup AS (
  SELECT * FROM ranked WHERE rn = 1
)
SELECT
  device, minute_utc, dataset_minute, cycle, samples, seq,
  {sig_names},
  CAST(COALESCE(
    ({d['epoch']}(minute_utc) - {d['epoch']}(LAG(minute_utc) OVER (PARTITION BY device ORDER BY minute_utc))) / 60 - 1,
    0) AS INT) AS gap_minutes,
  source_file, ingested_at
FROM dedup
""".strip()
