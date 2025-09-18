"""Builds the static data the site reads, with a checksum manifest.

The site reads `manifest.json` first and then each listed file. A publish is refused when the
previous manifest exists but its files cannot all be read back with matching checksums, or
when a series would shrink by more than the allowed share; both point to lost state.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

MANIFEST = "manifest.json"


class PublishRefused(RuntimeError):
    pass


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _dump(obj) -> bytes:
    return (json.dumps(obj, separators=(",", ":"), ensure_ascii=False, default=str) + "\n").encode()


@dataclass
class Snapshot:
    files: dict[str, bytes]
    counts: dict[str, int]
    generated_replay_time: str


def read_manifest(out_dir: Path) -> dict | None:
    p = out_dir / MANIFEST
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def verify_previous(out_dir: Path) -> dict | None:
    man = read_manifest(out_dir)
    if man is None:
        return None
    for name, meta in man["files"].items():
        p = out_dir / name
        if not p.exists():
            raise PublishRefused(f"previous state incomplete: {name} missing")
        if _sha(p.read_bytes()) != meta["sha256"]:
            raise PublishRefused(f"previous state changed outside publish: {name}")
    return man


def publish(snapshot: Snapshot, out_dir: Path, max_shrink: float = 0.5,
            allow_shrink: set[str] | None = None) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    prev = verify_previous(out_dir)
    allow_shrink = allow_shrink or set()
    if prev is not None:
        for name, n in snapshot.counts.items():
            before = prev.get("counts", {}).get(name)
            if before and name not in allow_shrink and n < before * (1 - max_shrink):
                raise PublishRefused(f"{name} would shrink from {before} to {n} records")
    files = {}
    for name, data in snapshot.files.items():
        p = out_dir / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        files[name] = {"sha256": _sha(data), "bytes": len(data)}
    man = {"version": 1, "generated_replay_time": snapshot.generated_replay_time,
           "files": files, "counts": snapshot.counts}
    (out_dir / MANIFEST).write_bytes(_dump(man))
    return man


def build_snapshot(silver: pd.DataFrame, scores: pd.DataFrame, threshold: float,
                   now: pd.Timestamp, days: int = 7) -> Snapshot:
    """Overview data: status, last-7-days health score (10-minute maxima), headline numbers."""
    scores = scores.copy()
    scores["minute_utc"] = pd.to_datetime(scores["minute_utc"]).dt.tz_localize("UTC") \
        if pd.to_datetime(scores["minute_utc"]).dt.tz is None else pd.to_datetime(scores["minute_utc"])
    recent = scores[scores["minute_utc"] > now - pd.Timedelta(days=days)]
    series = (recent.set_index("minute_utc")["score"].resample("10min").max().dropna()
              .reset_index())
    health = {
        "threshold": threshold,
        "unit": "health score (higher means less normal)",
        "points": [{"t": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "s": round(float(s), 3)}
                   for t, s in zip(series["minute_utc"], series["score"])],
        "alarms": [],
        "failures": [],
    }
    last = scores.sort_values("minute_utc").iloc[-1] if len(scores) else None
    silver_ts = pd.to_datetime(silver["minute_utc"])
    last_minute = silver_ts.max()
    if last_minute is not pd.NaT and last_minute.tzinfo is None:
        last_minute = last_minute.tz_localize("UTC")
    status = {
        "state": "normal",
        "warnings_24h": 0,
        "warnings_7d": 0,
        "last_data_utc": last_minute.strftime("%Y-%m-%dT%H:%M:%SZ") if len(silver) else None,
        "last_dataset_minute": str(silver.sort_values("minute_utc").iloc[-1]["dataset_minute"])
        if len(silver) else None,
        "replay_cycle": int(last["cycle"]) if last is not None else None,
        "model": str(last["model"]) if last is not None else None,
        "parts_checked_today": None,
        "parts_rejected_share": None,
    }
    return Snapshot(
        files={"overview/status.json": _dump(status), "overview/health_7d.json": _dump(health)},
        counts={"health_points": len(health["points"])},
        generated_replay_time=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
