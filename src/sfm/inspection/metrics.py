"""Evaluation metrics for the inspection model.

- Image AUROC: how well the image score separates good from defective images.
- Pixel AUPRO: per-region overlap. For each threshold, the share of each defect region that
  is marked, averaged over regions so a small scratch counts as much as a large dent, plotted
  against the false-positive rate on good pixels. The area up to a false-positive rate of 30%,
  divided by 0.3, gives a number between 0 and 1.
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage
from sklearn.metrics import roc_auc_score


def image_auroc(scores: np.ndarray, labels: np.ndarray) -> float:
    return float(roc_auc_score(labels, scores))


def aupro(maps: np.ndarray, masks: np.ndarray, fpr_limit: float = 0.3, n_thresholds: int = 300
          ) -> float:
    maps = np.asarray(maps, dtype=np.float32)
    masks = np.asarray(masks, dtype=bool)
    regions = []
    for i in range(len(masks)):
        lab, n = ndimage.label(masks[i])
        for r in range(1, n + 1):
            regions.append(maps[i][lab == r])
    if not regions:
        raise ValueError("no defect regions")
    normal = maps[~masks]
    lo, hi = float(maps.min()), float(maps.max())
    ths = np.linspace(hi, lo, n_thresholds)
    normal_sorted = np.sort(normal)
    fprs, pros = [], []
    for t in ths:
        fpr = 1.0 - np.searchsorted(normal_sorted, t, side="right") / len(normal_sorted)
        pro = float(np.mean([np.mean(r > t) for r in regions]))
        fprs.append(fpr)
        pros.append(pro)
    fprs = np.array([0.0] + fprs)
    pros = np.array([0.0] + pros)
    order = np.argsort(fprs, kind="stable")
    fprs, pros = fprs[order], pros[order]
    keep = fprs <= fpr_limit
    x, y = fprs[keep], pros[keep]
    if x[-1] < fpr_limit:
        j = np.searchsorted(fprs, fpr_limit)
        if j < len(fprs):
            x0, x1, y0, y1 = fprs[j - 1], fprs[j], pros[j - 1], pros[j]
            yl = y0 + (y1 - y0) * (fpr_limit - x0) / max(x1 - x0, 1e-12)
            x, y = np.append(x, fpr_limit), np.append(y, yl)
    return float(np.trapezoid(y, x) / fpr_limit)
