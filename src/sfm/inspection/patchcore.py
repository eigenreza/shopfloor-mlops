"""Patch-based anomaly detector for product images (PatchCore-style, CPU friendly).

1. A small pretrained CNN (torchvision ResNet-18, ImageNet weights) cut after its third
   block gives a grid of patch features; block-2 and block-3 features are combined and
   averaged over each 3x3 neighbourhood so every patch sees a little context.
2. A fixed random projection reduces each patch vector to 128 numbers.
3. The memory bank holds a coreset (greedy k-center selection) of the patch vectors of
   good training images: a few thousand vectors that cover what "good" looks like.
4. A new image's patch score is the distance to its nearest neighbour in the bank. The
   image score is the highest patch score; the heatmap is the patch-score grid, enlarged
   and smoothed.

Images are resized to 256 x 256. The exported ONNX model takes a normalised image and the
bank and returns the image score and a 256 x 256 heatmap.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image

SIZE = 256
PROJ_DIM = 128
SEED = 42
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)
BLUR_SIGMA = 4.0


def load_image(path: str | Path) -> np.ndarray:
    """RGB image resized to SIZE x SIZE, as float32 in [0, 1], shape (3, H, W)."""
    im = Image.open(path).convert("RGB").resize((SIZE, SIZE), Image.BILINEAR)
    return np.asarray(im, dtype=np.float32).transpose(2, 0, 1) / 255.0


def normalise(x: np.ndarray) -> np.ndarray:
    return (x - MEAN[:, None, None]) / STD[:, None, None]


def load_mask(path: str | Path | None) -> np.ndarray:
    if not path:
        return np.zeros((SIZE, SIZE), dtype=bool)
    m = Image.open(path).convert("L").resize((SIZE, SIZE), Image.NEAREST)
    return np.asarray(m) > 0


def _gaussian_kernel(sigma: float) -> torch.Tensor:
    r = int(round(3 * sigma))
    x = torch.arange(-r, r + 1, dtype=torch.float32)
    k = torch.exp(-(x ** 2) / (2 * sigma ** 2))
    k = k / k.sum()
    return k


class FeatureExtractor(torch.nn.Module):
    """ResNet-18 up to block 3, neighbourhood averaging and random projection."""

    def __init__(self, proj_dim: int | None = PROJ_DIM):
        super().__init__()
        from torchvision.models import ResNet18_Weights, resnet18

        net = resnet18(weights=ResNet18_Weights.IMAGENET1K_V1)
        self.stem = torch.nn.Sequential(net.conv1, net.bn1, net.relu, net.maxpool, net.layer1)
        self.layer2 = net.layer2
        self.layer3 = net.layer3
        g = torch.Generator().manual_seed(SEED)
        if proj_dim:
            p = torch.randn(384, proj_dim, generator=g) / np.sqrt(proj_dim)
            self.register_buffer("proj", p)
        else:
            self.proj = None
        self.eval()

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """(B, 3, 256, 256) -> (B, 32*32, D) patch vectors."""
        h = self.stem(x)
        f2 = self.layer2(h)
        f3 = self.layer3(f2)
        f2 = F.avg_pool2d(f2, 3, stride=1, padding=1)
        f3 = F.avg_pool2d(f3, 3, stride=1, padding=1)
        f3 = F.interpolate(f3, size=f2.shape[-2:], mode="bilinear", align_corners=False)
        f = torch.cat([f2, f3], dim=1)               # (B, 384, 32, 32)
        b, c, hh, ww = f.shape
        f = f.permute(0, 2, 3, 1).reshape(b, hh * ww, c)
        if self.proj is not None:
            f = f @ self.proj
        return f


class Scorer(torch.nn.Module):
    """Nearest-neighbour patch scores -> image score and smoothed heatmap."""

    def __init__(self, grid: int = 32):
        super().__init__()
        self.grid = grid
        k = _gaussian_kernel(BLUR_SIGMA)
        self.register_buffer("kx", k.view(1, 1, 1, -1))
        self.register_buffer("ky", k.view(1, 1, -1, 1))

    def forward(self, feats: torch.Tensor, bank: torch.Tensor):
        # squared distances via |a|^2 - 2ab + |b|^2, clamped for rounding
        a2 = (feats ** 2).sum(-1, keepdim=True)           # (B, P, 1)
        b2 = (bank ** 2).sum(-1).unsqueeze(0).unsqueeze(0)  # (1, 1, M)
        d2 = a2 - 2 * feats @ bank.t() + b2
        patch = torch.sqrt(torch.clamp(d2.min(dim=-1).values, min=0.0))  # (B, P)
        image_score = patch.max(dim=-1).values
        m = patch.view(-1, 1, self.grid, self.grid)
        m = F.interpolate(m, size=(SIZE, SIZE), mode="bilinear", align_corners=False)
        pad = self.kx.shape[-1] // 2
        m = F.conv2d(F.pad(m, (pad, pad, 0, 0), mode="replicate"), self.kx)
        m = F.conv2d(F.pad(m, (0, 0, pad, pad), mode="replicate"), self.ky)
        return image_score, m[:, 0]


class Detector(torch.nn.Module):
    """Image in, (image score, heatmap) out. The bank is an input so one graph serves
    every product type."""

    def __init__(self, proj_dim: int | None = PROJ_DIM):
        super().__init__()
        self.features = FeatureExtractor(proj_dim)
        self.scorer = Scorer()

    def forward(self, x: torch.Tensor, bank: torch.Tensor):
        return self.scorer(self.features(x), bank)


def greedy_coreset(vectors: torch.Tensor, n: int, seed: int = SEED) -> torch.Tensor:
    """Indices of n vectors chosen by greedy k-center (farthest point) selection.

    Each step needs the distance of every candidate to the newest centre, computed as
    |v|^2 - 2 v.c + |c|^2 with one matrix-vector product.
    """
    g = torch.Generator().manual_seed(seed)
    v = vectors.contiguous()
    norms = (v * v).sum(1)
    i = int(torch.randint(len(v), (1,), generator=g))
    idx = [i]
    dmin = norms - 2 * (v @ v[i]) + norms[i]
    for _ in range(n - 1):
        i = int(torch.argmax(dmin))
        idx.append(i)
        dmin = torch.minimum(dmin, norms - 2 * (v @ v[i]) + norms[i])
    return torch.tensor(idx)


@dataclass
class Bank:
    vectors: np.ndarray        # (M, D) float32
    product: str
    proj_dim: int | None


@torch.no_grad()
def extract(model: FeatureExtractor, paths: list[str], batch: int = 16) -> torch.Tensor:
    out = []
    for i in range(0, len(paths), batch):
        x = np.stack([normalise(load_image(p)) for p in paths[i:i + batch]])
        out.append(model(torch.from_numpy(x)))
    return torch.cat(out)  # (N, P, D)


@torch.no_grad()
def build_bank(model: FeatureExtractor, paths: list[str], size: int, product: str,
               max_candidates: int = 120_000) -> Bank:
    f = extract(model, paths)
    flat = f.reshape(-1, f.shape[-1])
    g = torch.Generator().manual_seed(SEED)
    if len(flat) > max_candidates:
        flat = flat[torch.randperm(len(flat), generator=g)[:max_candidates]]
    idx = greedy_coreset(flat, min(size, len(flat)))
    return Bank(flat[idx].numpy().astype(np.float32), product,
                model.proj.shape[1] if model.proj is not None else None)


@torch.no_grad()
def score_paths(det: Detector, bank: Bank, paths: list[str], batch: int = 16
                ) -> tuple[np.ndarray, np.ndarray]:
    bt = torch.from_numpy(bank.vectors)
    scores, maps = [], []
    for i in range(0, len(paths), batch):
        x = np.stack([normalise(load_image(p)) for p in paths[i:i + batch]])
        s, m = det(torch.from_numpy(x), bt)
        scores.append(s.numpy())
        maps.append(m.numpy().astype(np.float16))
    return np.concatenate(scores), np.concatenate(maps)
