"""Per-visitor rate limits and a global daily cap, kept in memory only.

A visitor is identified by a salted hash of the client address; the salt is random per
process, so hashes cannot be linked across restarts and no address is stored.
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
from collections import defaultdict, deque

_SALT = os.urandom(16)


def visitor_key(address: str | None) -> str:
    return hashlib.sha256(_SALT + (address or "unknown").encode()).hexdigest()[:16]


class RateLimiter:
    def __init__(self, per_visitor: int, window_s: int, daily_cap: int):
        self.per_visitor = per_visitor
        self.window_s = window_s
        self.daily_cap = daily_cap
        self.hits: dict[str, deque] = defaultdict(deque)
        self.day = time.strftime("%Y-%m-%d", time.gmtime())
        self.day_count = 0
        self.lock = threading.Lock()

    def check(self, key: str, now: float | None = None) -> tuple[bool, str | None]:
        now = time.time() if now is None else now
        with self.lock:
            today = time.strftime("%Y-%m-%d", time.gmtime(now))
            if today != self.day:
                self.day, self.day_count = today, 0
            if self.day_count >= self.daily_cap:
                return False, "daily limit for this service reached; try again tomorrow"
            q = self.hits[key]
            while q and now - q[0] > self.window_s:
                q.popleft()
            if len(q) >= self.per_visitor:
                return False, f"limit of {self.per_visitor} requests per {self.window_s // 60} minutes reached"
            q.append(now)
            self.day_count += 1
            return True, None
