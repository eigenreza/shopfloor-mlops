"""Collects the served model files into one folder for the API and the site.

models/
  rules.onnx               fallback copy of the maintenance champion (Rules)
  detector.onnx            inspection detector (shared by all products)
  bank_<product>.bin       memory bank per product (float32)
  inspection_meta.json     thresholds, review bands and heatmap display range per product

Run: python -m sfm.ml.package_models --out models
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

import joblib

from sfm.inspection.conformal import STRICTNESS, review_band
from sfm.ml.onnx_rules import build

ROOT = Path(__file__).resolve().parents[3]
WORK = ROOT / "data" / "work" / "models"
RESULTS = ROOT / "results"
PRODUCTS = ["pcb1", "capsules", "cashew"]


def package(out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    rules = joblib.load(WORK / "maintenance" / "rules.joblib")
    (out / "rules.onnx").write_bytes(build(rules).SerializeToString())
    shutil.copy2(WORK / "inspection" / "detector.onnx", out / "detector.onnx")
    meta = {"bank_dim": None, "products": {}}
    for p in PRODUCTS:
        res = json.loads((RESULTS / "inspection" / f"{p}.json").read_text())
        shutil.copy2(WORK / "inspection" / f"bank_{p}.bin", out / f"bank_{p}.bin")
        meta["bank_dim"] = res["bank"]["dim"]
        th = res["thresholds"]
        avail = [s.key for s in STRICTNESS if th[s.key]["threshold"] is not None]
        bands = {k: list(review_band(th, k)) for k in avail}
        t_lo = th["fewer_misses"]["threshold"]
        t_hi = max(th[k]["threshold"] for k in avail)
        meta["products"][p] = {"thresholds": th, "review_bands": bands,
                               "heat_range": [round(0.5 * t_lo, 4), round(1.2 * t_hi, 4)]}
    (out / "inspection_meta.json").write_text(json.dumps(meta, indent=1))
    files = {f.name: {"bytes": f.stat().st_size,
                      "sha256": hashlib.sha256(f.read_bytes()).hexdigest()}
             for f in sorted(out.iterdir()) if f.is_file() and f.name != "manifest.json"}
    (out / "manifest.json").write_text(json.dumps(files, indent=1))
    return files


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--out", default=str(ROOT / "models"))
    a = p.parse_args()
    for name, m in package(Path(a.out)).items():
        print(f"{name}: {m['bytes']:,} bytes")


if __name__ == "__main__":
    main()
