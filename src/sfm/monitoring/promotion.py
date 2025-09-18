"""Promotion rule and alias history (for promotions and rollbacks).

The challenger replaces the champion only if, on the latest labeled data, it has no more
false alarms per week and warns of no fewer failures. Without reported failures in the
period there is nothing to judge warnings by, so the champion stays."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path


def decide_promotion(champion: dict, challenger: dict) -> dict:
    cw, chw = champion.get("failures_warned"), challenger.get("failures_warned")
    cf, chf = champion["false_alarms_per_week"], challenger["false_alarms_per_week"]
    if cw is None or chw is None:
        return {"promote": False, "reason": "no failures reported in the period yet; champion kept"}
    if chf <= cf and chw >= cw:
        return {"promote": True,
                "reason": f"challenger no worse: {chf:.2f} vs {cf:.2f} false alarms per week, "
                          f"{chw} vs {cw} failures warned"}
    why = []
    if chf > cf:
        why.append(f"more false alarms per week ({chf:.2f} vs {cf:.2f})")
    if chw < cw:
        why.append(f"fewer failures warned ({chw} vs {cw})")
    return {"promote": False, "reason": "champion kept: challenger has " + " and ".join(why)}


class AliasLog:
    """Records every alias move, so the previous version is always known."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.doc = json.loads(self.path.read_text()) if self.path.exists() else {}

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.doc, indent=1))

    def history(self, model: str, alias: str) -> list[dict]:
        return self.doc.get(model, {}).get(alias, [])

    def current(self, model: str, alias: str) -> int | None:
        h = self.history(model, alias)
        return h[-1]["version"] if h else None

    def set(self, model: str, alias: str, version: int, reason: str) -> None:
        self.doc.setdefault(model, {}).setdefault(alias, []).append(
            {"version": int(version), "reason": reason,
             "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")})
        self._save()

    def rollback(self, model: str, alias: str, reason: str) -> int:
        h = self.history(model, alias)
        cur = self.current(model, alias)
        previous = [e["version"] for e in h if e["version"] != cur]
        if not previous:
            raise ValueError(f"no earlier version of {model}@{alias} to roll back to")
        v = previous[-1]
        self.set(model, alias, v, reason)
        return v
