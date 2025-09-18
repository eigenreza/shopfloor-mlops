"""Offline minute aggregation of whole recordings, identical to the gateway's aggregation.

The gateway aggregates one minute at a time (sfm.edge.core.aggregate_minute). For training
and the offline evaluation the same aggregation runs vectorized over months of data and
writes silver-format rows, so models see exactly what the live path produces. A parity test
checks the two give the same numbers.

MetroPT2 is logged at 1 Hz; it is first reduced to one sample per 10 seconds (the first
sample in each 10-second slot) to match MetroPT-3's published 0.1 Hz rate.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from sfm.common.signals import ALL_SIGNALS, ANALOG, DIGITAL, SHORT


def _round(x: pd.Series | np.ndarray) -> np.ndarray:
    v = np.round(np.asarray(x, dtype=float), 3)
    v[v == 0] = 0.0
    return v


def load_metropt3(path: str | Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    df = df.drop(columns=[c for c in df.columns if c.startswith("Unnamed")])
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    return df[["timestamp"] + ALL_SIGNALS].sort_values("timestamp").reset_index(drop=True)


def load_metropt2(path: str | Path) -> pd.DataFrame:
    """Read MetroPT2 and decimate to the first sample per 10-second slot."""
    cols = ", ".join(f'"{s}"' for s in ALL_SIGNALS)
    con = duckdb.connect()
    df = con.execute(f"""
        WITH src AS (
          SELECT CAST(timestamp AS TIMESTAMP) AS ts, {cols}
          FROM read_csv('{Path(path).as_posix()}', header=true)
        ), slotted AS (
          SELECT *, time_bucket(INTERVAL 10 SECOND, ts) AS slot,
                 ROW_NUMBER() OVER (PARTITION BY time_bucket(INTERVAL 10 SECOND, ts) ORDER BY ts) AS rn
          FROM src
        )
        SELECT ts AS timestamp, {cols} FROM slotted WHERE rn = 1 ORDER BY ts
    """).df()
    con.close()
    return df


def aggregate(raw: pd.DataFrame) -> pd.DataFrame:
    """Minute aggregates of a raw recording in silver column names (dataset clock).

    Matches aggregate_minute with `previous` set to the last sample of the preceding row,
    which is what the gateway does across consecutive minutes.
    """
    df = raw.sort_values("timestamp").reset_index(drop=True)
    minute = df["timestamp"].dt.floor("min")
    g = df.groupby(minute, sort=True)
    out = pd.DataFrame(index=g.size().index)
    out["samples"] = g.size().to_numpy()
    for s in ANALOG:
        k = SHORT[s]
        out[f"{k}_mean"] = _round(g[s].mean())
        out[f"{k}_min"] = _round(g[s].min())
        out[f"{k}_max"] = _round(g[s].max())
        out[f"{k}_last"] = _round(g[s].last())
    for s in DIGITAL:
        k = SHORT[s]
        on = (df[s] >= 0.5).astype(int)
        change = (on != on.shift(1)).astype(int)
        change.iloc[0] = 0
        out[f"{k}_on_share"] = _round(on.groupby(minute).mean())
        out[f"{k}_changes"] = change.groupby(minute).sum().astype(int).to_numpy()
    out.index.name = "dataset_minute"
    out = out.reset_index()
    gap = out["dataset_minute"].diff().dt.total_seconds().div(60).sub(1).fillna(0)
    out["gap_minutes"] = gap.astype(int)
    return out


def main() -> None:
    p = argparse.ArgumentParser(description="Aggregate a recording to minute rows")
    p.add_argument("--dataset", choices=["metropt3", "metropt2"], required=True)
    p.add_argument("--src", required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args()
    raw = load_metropt3(a.src) if a.dataset == "metropt3" else load_metropt2(a.src)
    agg = aggregate(raw)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    agg.to_parquet(a.out, index=False)
    print(f"{a.dataset}: {len(raw)} raw rows -> {len(agg)} minutes "
          f"({agg['dataset_minute'].min()} to {agg['dataset_minute'].max()})")


if __name__ == "__main__":
    main()
