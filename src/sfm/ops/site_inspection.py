"""Site data for Inspection: gallery, thresholds, metrics and the replayed line counts."""

from __future__ import annotations

import io
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image

from sfm.api.inspection import describe_location, overlay_png
from sfm.inspection.conformal import review_band

ROOT = Path(__file__).resolve().parents[3]
VISA = ROOT / "data" / "raw" / "visa" / "extracted"
WORK = ROOT / "data" / "work" / "models" / "inspection"
RESULTS = ROOT / "results" / "inspection"
MODELS = ROOT / "models"
PRODUCTS = {"pcb1": "Circuit board", "capsules": "Capsules", "cashew": "Cashew"}
SEED = 42


def _r(x, nd=4):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), nd)


def gallery(product: str, files: dict) -> list[dict]:
    d = np.load(WORK / f"test_{product}.npz", allow_pickle=False)
    labels, scores, maps, images = d["labels"], d["scores"], d["maps"], d["images"]
    meta = json.loads((MODELS / "inspection_meta.json").read_text())["products"][product]
    rng = np.random.default_rng(SEED)
    good = rng.choice(np.where(labels == 0)[0], 6, replace=False)
    bad = rng.choice(np.where(labels == 1)[0], 6, replace=False)
    order = rng.permutation(np.concatenate([good, bad]))
    out = []
    for k, i in enumerate(order, 1):
        im = Image.open(VISA / str(images[i])).convert("RGB").resize((256, 256), Image.BILINEAR)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=82, optimize=True)
        name = f"inspection/img/{product}-{k:02d}.jpg"
        files[name] = buf.getvalue()
        heat = overlay_png(im, maps[i].astype(np.float32), meta["heat_range"])
        import base64

        files[f"inspection/img/{product}-{k:02d}-heat.png"] = base64.b64decode(heat.split(",", 1)[1])
        out.append({"id": f"{product}-{k:02d}", "image": name, "heatmap": f"inspection/img/{product}-{k:02d}-heat.png",
                    "score": _r(scores[i]), "where": describe_location(maps[i].astype(np.float32)),
                    "truth": "defective" if labels[i] == 1 else "good",
                    "source": str(images[i]).split("/")[-1]})
    return out


def product_view(product: str, files: dict) -> dict:
    res = json.loads((RESULTS / f"{product}.json").read_text())
    test_scores = np.load(WORK / f"test_{product}.npz", allow_pickle=False)["scores"]
    meta = json.loads((MODELS / "inspection_meta.json").read_text())["products"][product]
    settings = {}
    for key, t in res["thresholds"].items():
        band = review_band(res["thresholds"], key) if t["threshold"] is not None else None
        s = {"label": t["label"], "alpha": t["alpha"], "threshold": _r(t["threshold"]),
             "available": t["threshold"] is not None, "reason": t["reason"],
             "review_band": [_r(x) for x in band] if band else None,
             "promise": f"at most {round(t['alpha'] * 100)} in 100 good parts are rejected"}
        if key in res["settings"]:
            r = res["settings"][key]
            review = int(((test_scores > band[0]) & (test_scores <= band[1])).sum())
            s["observed"] = {k: {"count": r[k]["count"], "of": r[k]["of"], "estimate": _r(r[k]["estimate"], 3),
                                 "interval": [_r(x, 3) for x in r[k]["interval_95"]]}
                             for k in ("false_reject_rate", "miss_rate")} | {
                "sent_to_review": {"count": review, "of": len(test_scores)}}
        settings[key] = s
    return {"product": product, "name": PRODUCTS[product], "gallery": gallery(product, files),
            "settings": settings,
            "metrics": {"image_auroc": _r(res["image_auroc"], 3), "pixel_aupro": _r(res["pixel_aupro_0.3"], 3),
                        "reference": {"image_auroc": _r(res["reference"]["image_auroc"], 3),
                                      "pixel_aupro": _r(res["reference"]["pixel_aupro_0.3"], 3),
                                      "description": res["reference"]["description"]},
                        "counts": res["counts"], "cpu_seconds_per_image": _r(res["cpu_seconds_per_image_pytorch"], 3)},
            "heat_range": meta["heat_range"], "bank": {"bytes": res["bank"]["bytes"], "dim": res["bank"]["dim"]}}


DEFECT_SHARE = 0.02  # replayed line: 2 in 100 parts drawn from the defective test images


def line_counts(now: pd.Timestamp) -> dict:
    """Replayed product line: one part per minute since local midnight. Each part is a test
    image of one of the three products, defective with probability DEFECT_SHARE, judged at the
    Balanced setting. The draw depends only on the minute, so the count is reproducible."""
    local = now.tz_convert("Europe/Oslo")
    minutes = int((local - local.normalize()).total_seconds() // 60)
    pools = []
    meta = json.loads((MODELS / "inspection_meta.json").read_text())["products"]
    for p in PRODUCTS:
        d = np.load(WORK / f"test_{p}.npz", allow_pickle=False)
        t = meta[p]["thresholds"]["balanced"]["threshold"]
        pools.append((d["scores"][d["labels"] == 0] > t, d["scores"][d["labels"] == 1] > t))
    day_seed = int(local.strftime("%Y%m%d"))
    rng = np.random.default_rng(day_seed)
    rejected = 0
    for i in range(minutes):
        good, bad = pools[i % len(pools)]
        pool = bad if rng.random() < DEFECT_SHARE else good
        rejected += bool(pool[rng.integers(len(pool))])
    return {"parts_checked_today": minutes, "parts_rejected": int(rejected),
            "rejected_share": _r(rejected / minutes, 4) if minutes else None, "setting": "balanced",
            "defect_share_assumed": DEFECT_SHARE,
            "note": "replayed: test images cycled through the line, 2 in 100 drawn from defective parts"}
