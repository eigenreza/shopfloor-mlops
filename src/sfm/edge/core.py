"""Edge gateway core logic, free of network code so it can be tested directly.

- `aggregate_minute` turns the raw samples of one minute into one telemetry message.
- `Outbox` is the store-and-forward buffer (SQLite): messages stay until the cloud acknowledges.
- `Budget` enforces the daily metered-block budget of the IoT Hub Free tier.
"""

from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

import numpy as np
import pandas as pd

from sfm.common.signals import ANALOG, DIGITAL, SHORT

BLOCK_BYTES = 512          # IoT Hub Free tier meters messages in 0.5 KB blocks
CONTRACT_VERSION = 1
DEVICE_ID = "apu-01"


def _r(x: float, nd: int = 3) -> float:
    # numpy rounding, so the offline aggregation (vectorized numpy) gives identical values
    v = float(np.round(float(x), nd))
    return 0.0 if v == 0 else v


def _iso_utc(ts: pd.Timestamp) -> str:
    return ts.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


def aggregate_minute(samples: list[dict], minute: pd.Timestamp, dataset_minute: pd.Timestamp,
                     cycle: int, previous: dict | None = None, device: str = DEVICE_ID) -> dict:
    """Aggregate one minute of samples.

    Analog signals: [mean, min, max, last]. Digital signals: [share of samples active,
    number of state changes] where the first sample is compared with `previous`, the last
    value of the minute before, when given.
    """
    rows = sorted(samples, key=lambda r: r["ts"])
    if not rows:
        raise ValueError("no samples")
    a = {}
    for name in ANALOG:
        vals = [r[name] for r in rows if r.get(name) is not None and not math.isnan(r[name])]
        if vals:
            a[SHORT[name]] = [_r(sum(vals) / len(vals)), _r(min(vals)), _r(max(vals)), _r(vals[-1])]
    d = {}
    for name in DIGITAL:
        vals = [r[name] for r in rows if r.get(name) is not None and not math.isnan(r[name])]
        if not vals:
            continue
        on = [1 if v >= 0.5 else 0 for v in vals]
        prev = previous.get(name) if previous else None
        seq = ([1 if prev >= 0.5 else 0] if prev is not None else []) + on
        changes = sum(1 for x, y in zip(seq, seq[1:]) if x != y)
        d[SHORT[name]] = [_r(sum(on) / len(on)), changes]
    return {
        "v": CONTRACT_VERSION,
        "k": "agg",
        "dev": device,
        "t": _iso_utc(minute),
        "dt": dataset_minute.strftime("%Y-%m-%dT%H:%M:%S"),
        "cyc": int(cycle),
        "n": len(rows),
        "a": a,
        "d": d,
    }


def encode(msg: dict) -> bytes:
    return json.dumps(msg, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def blocks(body: bytes) -> int:
    return max(1, math.ceil(len(body) / BLOCK_BYTES))


def minutes_closed(samples: Iterable[dict], watermark: pd.Timestamp) -> dict:
    """Group samples by minute and return the minutes that ended before the watermark."""
    groups: dict[pd.Timestamp, list[dict]] = defaultdict(list)
    for r in samples:
        groups[pd.Timestamp(r["ts"]).floor("min")].append(r)
    return {m: groups[m] for m in sorted(groups) if m + pd.Timedelta(minutes=1) <= watermark}


class Outbox:
    """Store-and-forward buffer. One row per minute; duplicates of a minute are ignored."""

    def __init__(self, path: str | Path):
        self.path = str(path)
        with self._db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS outbox (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                minute TEXT UNIQUE NOT NULL,
                body TEXT NOT NULL,
                sent INTEGER NOT NULL DEFAULT 0)""")
            db.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)")

    def _db(self):
        con = sqlite3.connect(self.path)
        con.execute("PRAGMA journal_mode=WAL")
        return con

    def put(self, minute: str, msg: dict) -> bool:
        with self._db() as db:
            cur = db.execute("INSERT OR IGNORE INTO outbox(minute, body) VALUES (?, ?)",
                             (minute, json.dumps(msg)))
            return cur.rowcount == 1

    def peek(self, n: int) -> list[tuple[int, dict]]:
        with self._db() as db:
            rows = db.execute("SELECT seq, body FROM outbox WHERE sent = 0 ORDER BY seq LIMIT ?",
                              (n,)).fetchall()
        out = []
        for seq, body in rows:
            m = json.loads(body)
            m["seq"] = seq
            out.append((seq, m))
        return out

    def ack(self, seqs: list[int]) -> None:
        with self._db() as db:
            db.executemany("UPDATE outbox SET sent = 1 WHERE seq = ?", [(s,) for s in seqs])

    def resend_from(self, minute: str) -> int:
        """Queues already sent messages from `minute` (inclusive) again, for a replay by date
        range after a downstream loss. Returns the number of messages queued again."""
        with self._db() as db:
            cur = db.execute("UPDATE outbox SET sent = 0 WHERE minute >= ? AND sent = 1", (minute,))
            return cur.rowcount

    def depth(self) -> int:
        with self._db() as db:
            return db.execute("SELECT COUNT(*) FROM outbox WHERE sent = 0").fetchone()[0]

    def last_minute(self) -> str | None:
        with self._db() as db:
            row = db.execute("SELECT MAX(minute) FROM outbox").fetchone()
        return row[0]

    def prune_sent(self, keep: int = 10_000) -> None:
        with self._db() as db:
            db.execute("""DELETE FROM outbox WHERE sent = 1 AND seq <
                (SELECT COALESCE(MAX(seq), 0) - ? FROM outbox)""", (keep,))

    def get_meta(self, k: str) -> str | None:
        with self._db() as db:
            row = db.execute("SELECT v FROM meta WHERE k = ?", (k,)).fetchone()
        return row[0] if row else None

    def set_meta(self, k: str, v: str) -> None:
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO meta(k, v) VALUES (?, ?)", (k, v))


class Budget:
    """Daily metered-block budget per UTC day, persisted to a small JSON file."""

    def __init__(self, path: str | Path, daily_blocks: int):
        self.path = Path(path)
        self.daily_blocks = daily_blocks
        self.state = json.loads(self.path.read_text()) if self.path.exists() else {}

    @staticmethod
    def _day(now: pd.Timestamp) -> str:
        return now.tz_convert("UTC").strftime("%Y-%m-%d")

    def used(self, now: pd.Timestamp) -> int:
        return self.state.get(self._day(now), {}).get("used", 0)

    def shortfall(self, now: pd.Timestamp) -> int:
        return self.state.get(self._day(now), {}).get("refused", 0)

    def try_spend(self, n: int, now: pd.Timestamp) -> bool:
        day = self._day(now)
        rec = self.state.setdefault(day, {"used": 0, "refused": 0})
        ok = rec["used"] + n <= self.daily_blocks
        if ok:
            rec["used"] += n
        else:
            rec["refused"] += n
        # keep a week of history
        for k in sorted(self.state)[:-7]:
            del self.state[k]
        self.path.write_text(json.dumps(self.state))
        return ok
