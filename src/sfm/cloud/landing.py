"""Landing: check each telemetry batch before it enters the lakehouse.

A batch is a list of telemetry messages. Every message is validated against the versioned
data contract, then the batch runs through the Great Expectations suite (plausible ranges,
consistency, uniqueness; see sfm.cloud.expectations).
Messages that pass are written as newline-delimited JSON to the landing area; messages that
fail go to quarantine with a report naming each failed check, so one bad message never holds
back good data. File names are derived from the device and
the sequence range, so landing the same batch twice writes the same file.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from jsonschema import Draft202012Validator


def _contract_path() -> Path:
    """The versioned contract: next to the source tree, in the working directory, or in the
    image's /app (an installed package has no repository around it)."""
    rel = Path("contracts") / "telemetry" / "v1.schema.json"
    for base in (Path(__file__).resolve().parents[3], Path.cwd(), Path("/app")):
        if (base / rel).exists():
            return base / rel
    raise FileNotFoundError(f"data contract {rel} not found")


CONTRACT = _contract_path()

@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    return Draft202012Validator(json.loads(CONTRACT.read_text(encoding="utf-8")))


@dataclass
class BatchReport:
    good: int = 0
    bad: int = 0
    reasons: list[str] = field(default_factory=list)
    checks: dict[str, int] = field(default_factory=dict)
    expectations: dict = field(default_factory=dict)
    bad_ids: set = field(default_factory=set)

    @property
    def ok(self) -> bool:
        return self.bad == 0 and not self.reasons

    def fail(self, check: str, reason: str) -> None:
        self.checks[check] = self.checks.get(check, 0) + 1
        self.reasons.append(reason)

    def to_dict(self) -> dict:
        return {"ok": self.ok, "good": self.good, "bad": self.bad,
                "failed_checks": self.checks, "reasons": self.reasons[:50],
                "expectations": self.expectations}


def check_batch(messages: list[dict]) -> BatchReport:
    """Contract check per message, then the Great Expectations suite on the valid ones."""
    from sfm.cloud.expectations import validate

    rep = BatchReport()
    bad_seqs: set = set()
    valid = []
    for m in messages:
        errors = sorted(_validator().iter_errors(m), key=lambda e: list(e.path))
        for e in errors:
            where = "/".join(str(p) for p in e.path) or "(message)"
            rep.fail("contract", f"seq {m.get('seq')}: contract: {where}: {e.message}")
        if errors:
            bad_seqs.add(id(m))
        else:
            valid.append(m)
    if valid:
        gx_result = validate(valid)
        rep.expectations = {k: v for k, v in gx_result.items() if k != "failures_by_seq"}
        for seq, items in gx_result["failures_by_seq"].items():
            for check, text in dict.fromkeys(items):
                rep.fail(check, f"seq {seq}: {text}")
            for m in valid:
                if m["seq"] == seq:
                    bad_seqs.add(id(m))
    rep.bad = len(bad_seqs)
    rep.good = len(messages) - rep.bad
    rep.bad_ids = bad_seqs
    return rep


class Sink(Protocol):
    def write(self, path: str, data: bytes) -> None: ...
    def read(self, path: str) -> bytes | None: ...


class LocalSink:
    """Writes to a local folder. The cloud sink writes the same paths to a volume."""

    def __init__(self, root: str | Path):
        self.root = Path(root)

    def write(self, path: str, data: bytes) -> None:
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(p)

    def read(self, path: str) -> bytes | None:
        p = self.root / path
        return p.read_bytes() if p.exists() else None


def _name(messages: list[dict]) -> tuple[str, str]:
    seqs = [int(m.get("seq", 0)) for m in messages if isinstance(m.get("seq"), int)] or [0]
    first = min(messages, key=lambda m: str(m.get("t", "")))
    day = str(first.get("t", "unknown"))[:10] or "unknown"
    dev = str(first.get("dev", "unknown"))
    return day, f"{dev}-{min(seqs):012d}-{max(seqs):012d}.json"


def _body(messages: list[dict]) -> bytes:
    lines = [json.dumps(m, separators=(",", ":")) for m in sorted(messages, key=lambda m: m.get("seq", 0))]
    return ("\n".join(lines) + "\n").encode("utf-8")


def land_batch(messages: list[dict], sink: Sink) -> list[dict]:
    """Checks a batch and writes its good messages to landing and any failing messages, with a
    report, to quarantine. Returns one entry per file written: area, path, messages."""
    if not messages:
        return []
    rep = check_batch(messages)
    good = [m for m in messages if id(m) not in rep.bad_ids]
    bad = [m for m in messages if id(m) in rep.bad_ids]
    out = []
    if good:
        day, fname = _name(good)
        path = f"landing/telemetry/date={day}/{fname}"
        sink.write(path, _body(good))
        out.append({"area": "landing", "path": path, "messages": len(good)})
    if bad:
        day, fname = _name(bad)
        path = f"quarantine/telemetry/date={day}/{fname}"
        sink.write(path, _body(bad))
        sink.write(path + ".report.json", json.dumps(rep.to_dict(), indent=1).encode("utf-8"))
        out.append({"area": "quarantine", "path": path, "messages": len(bad)})
    return out
