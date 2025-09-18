"""Pixel-level AUPRO and image-level AUROC."""

import numpy as np
import pytest

from sfm.inspection.metrics import aupro, image_auroc


def _case(perfect: bool):
    rng = np.random.default_rng(0)
    masks = np.zeros((4, 32, 32), dtype=bool)
    masks[2, 4:10, 4:10] = True
    masks[3, 20:28, 18:30] = True
    masks[3, 2:5, 2:5] = True
    maps = rng.uniform(0, 0.5, size=masks.shape).astype(np.float32)
    if perfect:
        maps[masks] = 1.0
    return maps, masks


def test_perfect_maps_give_aupro_one():
    maps, masks = _case(True)
    assert aupro(maps, masks) == pytest.approx(1.0, abs=1e-3)


def test_random_maps_give_low_aupro():
    rng = np.random.default_rng(1)
    masks = np.zeros((4, 128, 128), dtype=bool)
    masks[1, 10:60, 10:60] = True
    masks[2, 40:120, 30:90] = True
    masks[3, 0:50, 70:128] = True
    maps = rng.uniform(size=masks.shape).astype(np.float32)
    # random maps: PRO roughly equals FPR, so the normalised area up to 0.3 is about 0.15
    assert aupro(maps, masks) == pytest.approx(0.15, abs=0.05)


def test_each_region_counts_equally():
    maps, masks = _case(False)
    # detect only the small region of image 3 perfectly
    maps2 = maps.copy()
    maps2[3, 2:5, 2:5] = 1.0
    a_small = aupro(maps2, masks)
    maps3 = maps.copy()
    maps3[3, 20:28, 18:30] = 1.0
    a_large = aupro(maps3, masks)
    assert a_small == pytest.approx(a_large, abs=0.02)


def test_image_auroc():
    assert image_auroc(np.array([0.1, 0.2, 0.8, 0.9]), np.array([0, 0, 1, 1])) == 1.0
    assert image_auroc(np.array([0.9, 0.8, 0.2, 0.1]), np.array([0, 0, 1, 1])) == 0.0
