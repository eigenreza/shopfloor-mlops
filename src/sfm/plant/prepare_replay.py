"""Prepares the controller's replay file: MetroPT-3 from go-live (1 May 2020) onward.

Values are stored as 32-bit floats; the signals carry at most three decimals, so nothing
is lost. The file is rebuilt from the public dataset wherever it is missing.

Run: python -m sfm.plant.prepare_replay --raw <MetroPT3 csv> --out data/work/replay/metropt3_replay.parquet
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from sfm.common.signals import ALL_SIGNALS

GO_LIVE_DATASET = "2020-05-01"


def prepare(raw: Path, out: Path, start: str = GO_LIVE_DATASET) -> dict:
    df = pd.read_csv(raw)
    df = df.drop(columns=[c for c in df.columns if c.startswith("Unnamed")])
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df = df[df["timestamp"] >= start].sort_values("timestamp")
    df[ALL_SIGNALS] = df[ALL_SIGNALS].astype(np.float32)
    out.parent.mkdir(parents=True, exist_ok=True)
    df[["timestamp"] + ALL_SIGNALS].to_parquet(out, index=False, compression="zstd")
    return {"rows": len(df), "first": str(df["timestamp"].min()), "last": str(df["timestamp"].max()),
            "bytes": out.stat().st_size}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--raw", required=True)
    p.add_argument("--out", default="data/work/replay/metropt3_replay.parquet")
    a = p.parse_args()
    print(prepare(Path(a.raw), Path(a.out)))


if __name__ == "__main__":
    main()
