"""Pushes local data into a Unity Catalog volume (the free workspace cannot pull from outside):
landed telemetry, the historian extract, and the drift reference for monitoring.

Run: python -m sfm.ops.upload_dev --volume /Volumes/workspace/sfm_dev/raw
"""

from __future__ import annotations

import argparse
import io
import os
from pathlib import Path

import pandas as pd

from sfm.cloud.volume import VolumeSink

ROOT = Path(__file__).resolve().parents[3]
DRIFT_FEATURES = ["tp3_mean_60", "res_mean_60", "dvp_mean_60", "oil_mean_60", "cur_mean_60", "loaded_share_60"]


def upload_tree(sink: VolumeSink, local: Path, prefix: str) -> int:
    n = 0
    for p in sorted(local.rglob("*")):
        if p.is_file() and not p.name.endswith(".tmp"):
            sink.write(f"{prefix}/{p.relative_to(local).as_posix()}", p.read_bytes())
            n += 1
    return n


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("--volume", required=True)
    a.add_argument("--telemetry", default=str(ROOT / "data" / "work" / "live" / "volume" / "landing"))
    a.add_argument("--historian", default=str(ROOT / "data" / "work" / "migration-dev" / "landing" / "historian"))
    args = a.parse_args()
    sink = VolumeSink(os.environ["DATABRICKS_HOST"], os.environ["DATABRICKS_TOKEN"], args.volume)
    n_t = upload_tree(sink, Path(args.telemetry), "landing")
    n_h = upload_tree(sink, Path(args.historian), "landing/historian")
    f = pd.read_parquet(ROOT / "data" / "work" / "features" / "metropt3.parquet")
    f["dataset_minute"] = pd.to_datetime(f["dataset_minute"])
    ref = f[(f["dataset_minute"] >= "2020-02-01") & (f["dataset_minute"] < "2020-04-01")][DRIFT_FEATURES]
    buf = io.BytesIO()
    ref.sample(n=min(20000, len(ref)), random_state=42).to_parquet(buf, index=False)
    artifacts = args.volume.rsplit("/", 1)[0] + "/artifacts"
    VolumeSink(os.environ["DATABRICKS_HOST"], os.environ["DATABRICKS_TOKEN"], artifacts).write(
        "reference/training_reference.parquet", buf.getvalue())
    print(f"telemetry files {n_t}, historian files {n_h}, drift reference rows {min(20000, len(ref))}")


if __name__ == "__main__":
    main()
