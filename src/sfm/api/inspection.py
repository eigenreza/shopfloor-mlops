"""Scores an uploaded product image with the exported ONNX detector and a product's bank."""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image

from sfm.inspection.conformal import review_band

MAGMA = np.array(json.loads((Path(__file__).resolve().parents[1] / "inspection" / "magma.json")
                            .read_text()), dtype=np.uint8)
SIZE = 256
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)
MAX_BYTES = 2 * 1024 * 1024


class Inspector:
    def __init__(self, model_dir: str | Path):
        import onnxruntime as ort

        self.dir = Path(model_dir)
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1
        self.session = ort.InferenceSession(str(self.dir / "detector.onnx"), opts,
                                            providers=["CPUExecutionProvider"])
        self.meta = json.loads((self.dir / "inspection_meta.json").read_text())
        self._banks: dict[str, np.ndarray] = {}

    def bank(self, product: str) -> np.ndarray:
        if product not in self._banks:
            dim = self.meta["bank_dim"]
            self._banks[product] = np.fromfile(self.dir / f"bank_{product}.bin", dtype=np.float32).reshape(-1, dim)
        return self._banks[product]

    @staticmethod
    def preprocess(data: bytes) -> tuple[np.ndarray, Image.Image]:
        if len(data) > MAX_BYTES:
            raise ValueError("image larger than 2 MB")
        im = Image.open(io.BytesIO(data))
        im.verify()
        im = Image.open(io.BytesIO(data)).convert("RGB").resize((SIZE, SIZE), Image.BILINEAR)
        x = np.asarray(im, dtype=np.float32).transpose(2, 0, 1) / 255.0
        x = (x - MEAN[:, None, None]) / STD[:, None, None]
        return x[None].astype(np.float32), im

    def score(self, product: str, data: bytes, setting: str = "balanced") -> dict:
        if product not in self.meta["products"]:
            raise KeyError(product)
        x, im = self.preprocess(data)
        score, heat = self.session.run(None, {"image": x, "bank": self.bank(product)})
        s = float(score[0])
        th = self.meta["products"][product]["thresholds"]
        t = th[setting]["threshold"]
        if t is None:
            raise ValueError(th[setting]["reason"])
        lo, hi = review_band(th, setting)
        verdict = "defect" if s > hi else ("check" if s > lo or s > t else "good")
        return {"product": product, "setting": setting, "score": round(s, 4),
                "threshold": round(t, 4), "verdict": verdict,
                "where": describe_location(heat[0]),
                "heatmap_png": overlay_png(im, heat[0], self.meta["products"][product]["heat_range"])}


def describe_location(heat: np.ndarray) -> str:
    y, x = np.unravel_index(int(np.argmax(heat)), heat.shape)
    v = "top" if y < SIZE / 3 else ("bottom" if y > 2 * SIZE / 3 else "middle")
    h = "left" if x < SIZE / 3 else ("right" if x > 2 * SIZE / 3 else "centre")
    if v == "middle" and h == "centre":
        return "near the centre"
    if v == "middle":
        return f"near the {h} edge"
    if h == "centre":
        return f"near the {v} edge"
    return f"near the {v} {h}"


def overlay_png(im: Image.Image, heat: np.ndarray, heat_range: list[float], alpha: float = 0.4) -> str:
    lo, hi = heat_range
    norm = np.clip((heat - lo) / max(hi - lo, 1e-6), 0, 1)
    colour = MAGMA[(norm * 255).astype(np.uint8)]
    grey = np.asarray(im.convert("L").convert("RGB"), dtype=np.float32) * 0.8
    out = (grey * (1 - alpha) + colour.astype(np.float32) * alpha).clip(0, 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(out).save(buf, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
