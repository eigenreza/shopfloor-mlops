"""Train, calibrate and evaluate the inspection model for each product type.

Per product (the dataset's one-class split):
- 20% of the good training images (seed 42, at least 50) are held out for calibration.
- The memory bank is built from the other good training images.
- Conformal thresholds for the three strictness settings come from the calibration scores.
- The test split is scored: image AUROC, pixel AUPRO, and at each setting the miss rate
  (defective parts passed) and false-reject rate (good parts rejected) with bootstrap
  intervals over images.
- A reference version without projection and with a larger bank measures what the compact
  model gives up.
- The detector is exported to ONNX (shared by all products); each bank is a small binary file.

Run: python -m sfm.inspection.train --products pcb1 capsules cashew
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import time
from pathlib import Path

import numpy as np
import torch

from sfm.inspection.conformal import STRICTNESS, bootstrap_rate, review_band, strictness_thresholds
from sfm.inspection.metrics import aupro, image_auroc
from sfm.inspection.patchcore import (
    SIZE,
    Detector,
    build_bank,
    load_mask,
    score_paths,
)

ROOT = Path(__file__).resolve().parents[3]
VISA = ROOT / "data" / "raw" / "visa" / "extracted"
MODELS = ROOT / "data" / "work" / "models" / "inspection"
RESULTS = ROOT / "results" / "inspection"
SEED = 42
BANK_SIZE = 4000
REFERENCE_BANK_SIZE = 10000
CAL_SHARE = 0.2
CAL_MIN = 50
N_BOOT = 2000


def split(product: str) -> dict[str, list[dict]]:
    rows = []
    with open(VISA / "split_csv" / "1cls.csv", newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["object"] == product:
                rows.append(r)
    train = [r for r in rows if r["split"] == "train" and r["label"] == "normal"]
    test = [r for r in rows if r["split"] == "test"]
    rng = np.random.default_rng(SEED)
    order = rng.permutation(len(train))
    n_cal = max(CAL_MIN, int(round(CAL_SHARE * len(train))))
    cal = [train[i] for i in order[:n_cal]]
    fit = [train[i] for i in order[n_cal:]]
    return {"fit": fit, "cal": cal, "test": test}


def _paths(rows):
    return [str(VISA / r["image"]) for r in rows]


def _rates(scores, labels, th, key):
    lo, hi = review_band(th, key)
    t = th[key]["threshold"]
    good = labels == 0
    bad = labels == 1
    rejected = scores > t
    out = {}
    est, lo_i, hi_i = bootstrap_rate(rejected[good].astype(int), N_BOOT, SEED)
    out["false_reject_rate"] = {"estimate": est, "interval_95": [lo_i, hi_i], "count": int(rejected[good].sum()),
                                "of": int(good.sum())}
    missed = ~rejected[bad]
    est, lo_i, hi_i = bootstrap_rate(missed.astype(int), N_BOOT, SEED)
    out["miss_rate"] = {"estimate": est, "interval_95": [lo_i, hi_i], "count": int(missed.sum()),
                        "of": int(bad.sum())}
    review = (scores > lo) & (scores <= hi)
    out["sent_to_review"] = {"count": int(review.sum()), "of": len(scores)}
    return out


def evaluate(det: Detector, bank, sp: dict) -> dict:
    cal_scores, _ = score_paths(det, bank, _paths(sp["cal"]))
    th = strictness_thresholds(cal_scores)
    t0 = time.perf_counter()
    test_scores, maps = score_paths(det, bank, _paths(sp["test"]))
    seconds = (time.perf_counter() - t0) / len(sp["test"])
    labels = np.array([1 if r["label"] == "anomaly" else 0 for r in sp["test"]])
    masks = np.stack([load_mask(VISA / r["mask"] if r["mask"] else None) for r in sp["test"]])
    res = {
        "image_auroc": image_auroc(test_scores, labels),
        "pixel_aupro_0.3": aupro(maps.astype(np.float32), masks),
        "thresholds": th,
        "settings": {s.key: _rates(test_scores, labels, th, s.key) for s in STRICTNESS
                     if th[s.key]["threshold"] is not None},
        "cpu_seconds_per_image_pytorch": seconds,
        "counts": {"fit_good": len(sp["fit"]), "calibration_good": len(sp["cal"]),
                   "test_good": int((labels == 0).sum()), "test_defective": int((labels == 1).sum())},
    }
    return res, test_scores, maps, labels


def export_onnx(det: Detector, path: Path, bank_dim: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    x = torch.zeros(1, 3, SIZE, SIZE)
    bank = torch.zeros(BANK_SIZE, bank_dim)
    torch.onnx.export(det, (x, bank), str(path), input_names=["image", "bank"],
                      output_names=["score", "heatmap"],
                      dynamic_axes={"image": {0: "batch"}, "bank": {0: "bank_size"},
                                    "score": {0: "batch"}, "heatmap": {0: "batch"}},
                      opset_version=17, dynamo=False)


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _clean(o):
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if math.isnan(float(o)) else round(float(o), 6)
    if isinstance(o, np.integer):
        return int(o)
    return o


def run(products: list[str], reference: bool = True) -> dict:
    torch.manual_seed(SEED)
    torch.set_num_threads(max(1, torch.get_num_threads()))
    MODELS.mkdir(parents=True, exist_ok=True)
    det = Detector()
    onnx_path = MODELS / "detector.onnx"
    export_onnx(det, onnx_path, det.features.proj.shape[1])
    summary = {"detector_onnx_bytes": onnx_path.stat().st_size, "products": {}}
    for product in products:
        sp = split(product)
        t0 = time.perf_counter()
        bank = build_bank(det.features, _paths(sp["fit"]), BANK_SIZE, product)
        build_s = time.perf_counter() - t0
        bank_path = MODELS / f"bank_{product}.bin"
        bank.vectors.astype(np.float32).tofile(bank_path)
        res, scores, maps, labels = evaluate(det, bank, sp)
        res["bank"] = {"vectors": int(bank.vectors.shape[0]), "dim": int(bank.vectors.shape[1]),
                       "bytes": bank_path.stat().st_size, "sha256": _sha(bank_path),
                       "build_seconds": build_s}
        np.savez_compressed(MODELS / f"test_{product}.npz", scores=scores, maps=maps, labels=labels,
                            images=np.array([r["image"] for r in sp["test"]]),
                            masks=np.array([r["mask"] for r in sp["test"]]))
        if reference:
            ref_det = Detector(proj_dim=None)
            ref_bank = build_bank(ref_det.features, _paths(sp["fit"]), REFERENCE_BANK_SIZE, product)
            ref_res, *_ = evaluate(ref_det, ref_bank, sp)
            res["reference"] = {"description": f"no projection (384 numbers per patch), "
                                f"{REFERENCE_BANK_SIZE}-vector bank",
                                "image_auroc": ref_res["image_auroc"],
                                "pixel_aupro_0.3": ref_res["pixel_aupro_0.3"]}
        summary["products"][product] = res
        RESULTS.mkdir(parents=True, exist_ok=True)
        (RESULTS / f"{product}.json").write_text(json.dumps(_clean(res), indent=1) + "\n",
                                                 encoding="utf-8")
        print(product, f"AUROC {res['image_auroc']:.3f} AUPRO {res['pixel_aupro_0.3']:.3f}",
              "ref" if reference else "", res.get("reference", {}))
    summary["detector_sha256"] = _sha(onnx_path)
    (RESULTS / "summary.json").write_text(json.dumps(_clean(summary), indent=1) + "\n",
                                          encoding="utf-8")
    return summary


def main() -> None:
    p = argparse.ArgumentParser(description="Inspection model training and evaluation")
    p.add_argument("--products", nargs="+", default=["pcb1", "capsules", "cashew"])
    p.add_argument("--no-reference", action="store_true")
    a = p.parse_args()
    run(a.products, reference=not a.no_reference)


if __name__ == "__main__":
    main()
