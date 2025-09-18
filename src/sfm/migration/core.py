"""Historian migration core: incremental extraction with a watermark, and reconciliation.

Extraction reads rows strictly after the stored watermark, in time order and in chunks, up to
an upper bound, and writes each chunk as a Parquet file before moving the watermark. A run
that stops part way resumes from the last written chunk.

Reconciliation compares source and target per day: row count, first and last timestamp, and
an order-independent checksum (the sum, modulo 2^32, of a 32-bit hash of each row's canonical
text). The canonical text uses three decimals per signal, the precision the historian stores.
The same function runs on both sides, so a match means the same rows arrived.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Protocol

import pandas as pd

from sfm.common.signals import ALL_SIGNALS


def _fmt(v) -> str:
    s = f"{float(v):.3f}"
    return "0.000" if s == "-0.000" else s


def canonical_row(r: dict) -> str:
    ts = pd.Timestamp(r["ts"])
    ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
    return ts.strftime("%Y-%m-%dT%H:%M:%S") + "|" + "|".join(_fmt(r[s]) for s in ALL_SIGNALS)


def row_hash(r: dict) -> int:
    return int(hashlib.md5(canonical_row(r).encode("ascii")).hexdigest()[:8], 16)


def day_stats(frame: pd.DataFrame) -> dict[str, dict]:
    if frame.empty:
        return {}
    f = frame.copy()
    f["ts"] = pd.to_datetime(f["ts"], utc=True)
    f["_h"] = [row_hash(r) for r in f.to_dict("records")]
    f["_day"] = f["ts"].dt.strftime("%Y-%m-%d")
    out = {}
    for day, g in f.groupby("_day"):
        out[day] = {"rows": len(g), "first": g["ts"].min().isoformat(),
                    "last": g["ts"].max().isoformat(), "checksum": int(g["_h"].sum() % 2 ** 32)}
    return out


class Source(Protocol):
    def fetch(self, after: pd.Timestamp | None, upper: pd.Timestamp | None, limit: int
              ) -> list[dict]: ...
    def stats_by_day(self) -> dict[str, dict]: ...


class MemorySource:
    """In-memory source for tests."""

    def __init__(self, rows: list[dict]):
        self.rows = rows

    def fetch(self, after, upper, limit):
        sel = [r for r in sorted(self.rows, key=lambda r: r["ts"])
               if (after is None or r["ts"] > after) and (upper is None or r["ts"] <= upper)]
        return sel[:limit]

    def stats_by_day(self):
        return day_stats(pd.DataFrame(self.rows))


class ParquetTarget:
    """Landing area for historian rows: Parquet chunks plus a watermark file."""

    def __init__(self, root: str | Path, prefix: str = "landing/historian"):
        self.root = Path(root)
        self.dir = self.root / prefix
        self.state = self.root / "_checkpoints" / "historian_watermark.json"

    def watermark(self) -> pd.Timestamp | None:
        if not self.state.exists():
            return None
        return pd.Timestamp(json.loads(self.state.read_text())["watermark"])

    def write_chunk(self, rows: list[dict]) -> Path:
        df = pd.DataFrame(rows)
        df["ts"] = pd.to_datetime(df["ts"], utc=True)
        first, last = df["ts"].min(), df["ts"].max()
        day = first.strftime("%Y-%m-%d")
        p = self.dir / f"date={day}" / f"part-{first.strftime('%Y%m%dT%H%M%S')}-{last.strftime('%Y%m%dT%H%M%S')}.parquet"
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        df.to_parquet(tmp, index=False)
        tmp.replace(p)
        self.state.parent.mkdir(parents=True, exist_ok=True)
        self.state.write_text(json.dumps({"watermark": last.isoformat()}))
        return p

    def read_all(self) -> pd.DataFrame:
        files = sorted(self.dir.glob("date=*/*.parquet"))
        if not files:
            return pd.DataFrame(columns=["ts"] + ALL_SIGNALS)
        return pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)

    def overwrite(self, df: pd.DataFrame) -> None:
        for f in self.dir.glob("date=*/*.parquet"):
            f.unlink()
        p = self.dir / "date=all" / "part-rewritten.parquet"
        p.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(p, index=False)

    def stats_by_day(self) -> dict[str, dict]:
        return day_stats(self.read_all())


def extract_incremental(src: Source, tgt: ParquetTarget, chunk: int = 50_000,
                        upper: pd.Timestamp | None = None) -> dict:
    total, files = 0, 0
    while True:
        wm = tgt.watermark()
        rows = src.fetch(wm, upper, chunk)
        if not rows:
            break
        # never split rows that share the last timestamp across two chunks
        if len(rows) == chunk:
            last = rows[-1]["ts"]
            head = [r for r in rows if r["ts"] < last]
            rows = head if head else rows
        tgt.write_chunk(rows)
        total += len(rows)
        files += 1
    return {"rows": total, "files": files, "watermark": str(tgt.watermark())}


def reconcile(src: Source, tgt: ParquetTarget) -> dict:
    s, t = src.stats_by_day(), tgt.stats_by_day()
    days = []
    for day in sorted(set(s) | set(t)):
        a, b = s.get(day), t.get(day)
        if a is None or b is None:
            match, reason = False, "missing day"
        elif a["rows"] != b["rows"]:
            match, reason = False, "row count"
        elif a["checksum"] != b["checksum"] or a["first"] != b["first"] or a["last"] != b["last"]:
            match, reason = False, "checksum"
        else:
            match, reason = True, None
        days.append({"day": day, "source_rows": a["rows"] if a else 0,
                     "target_rows": b["rows"] if b else 0,
                     "source_checksum": a["checksum"] if a else None,
                     "target_checksum": b["checksum"] if b else None,
                     "match": match, "reason": reason})
    return {"ok": all(d["match"] for d in days), "days": days,
            "source_rows": sum(d["source_rows"] for d in days),
            "target_rows": sum(d["target_rows"] for d in days)}
