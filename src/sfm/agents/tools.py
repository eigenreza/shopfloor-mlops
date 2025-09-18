"""The assistant's tools: read-only, parameterized views of the plant's data.

The model never writes SQL. Each tool takes a few checked parameters and returns a small JSON
object. `draft_work_order` creates a draft only; nothing is ever sent, and the agent cannot
approve a draft. The same functions are served by the MCP server (sfm.agents.mcp_server).
"""

from __future__ import annotations

import json
import math
import os
import re
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from sfm.common.paths import repo_root

ROOT = repo_root()
DEFAULT_SNAPSHOT = ROOT / "tests" / "fixtures" / "agent_snapshot"
PUBLISHED_SNAPSHOT = "https://eigenreza.github.io/shopfloor-mlops/data/agent"
DOCS = ROOT / "docs"

SIGNALS = {"tp2": "compressor pressure", "tp3": "pneumatic panel pressure",
           "h1": "separator filter pressure", "dvp": "dryer tower pressure drop",
           "res": "reservoir pressure", "oil": "oil temperature", "cur": "motor current"}
SIGNAL_ALIASES = {
    "compressor pressure": "tp2", "tp2": "tp2", "panel pressure": "tp3", "pressure": "tp3",
    "tp3": "tp3", "h1": "h1", "separator": "h1", "dv pressure": "dvp", "dryer": "dvp",
    "dvp": "dvp", "reservoir": "res", "reservoirs": "res", "res": "res",
    "oil": "oil", "oil temperature": "oil", "temperature": "oil",
    "motor current": "cur", "current": "cur", "cur": "cur",
}
PERIODS = {"24h": 24, "7d": 168, "30d": 720, "all": None}
PRIORITIES = {"low", "medium", "high"}


class ToolError(ValueError):
    pass


def default_snapshot() -> str:
    """SFM_AGENT_SNAPSHOT if set; else the frozen snapshot in the repository (tests and the
    evaluation); else the live snapshot the daily publish writes next to the site's data."""
    src = os.environ.get("SFM_AGENT_SNAPSHOT")
    if src:
        return src
    return str(DEFAULT_SNAPSHOT) if DEFAULT_SNAPSHOT.exists() else PUBLISHED_SNAPSHOT


@dataclass
class PlantData:
    snapshot_dir: Path | str = DEFAULT_SNAPSHOT
    docs_dir: Path = DOCS
    extra_docs: tuple = ()
    _cache: dict = field(default_factory=dict)
    _fetched: dict = field(default_factory=dict)

    def get(self, name: str):
        src = str(self.snapshot_dir)
        if src.startswith(("https://", "http://")):  # published snapshot, refreshed hourly
            if name not in self._cache or time.time() - self._fetched.get(name, 0) > 3600:
                with urllib.request.urlopen(f"{src.rstrip('/')}/{name}.json", timeout=15) as r:
                    self._cache[name] = json.loads(r.read())
                self._fetched[name] = time.time()
            return self._cache[name]
        if name not in self._cache:
            self._cache[name] = json.loads((Path(src) / f"{name}.json").read_text(encoding="utf-8"))
        return self._cache[name]


def _hours_before(as_of: str, iso: str) -> float:
    from datetime import datetime

    a = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
    b = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return (a - b).total_seconds() / 3600


# ---------------- tools ----------------

def machine_status(data: PlantData) -> dict:
    """Current state of the compressed-air unit: normal, warning or alarm, with the latest
    health score, the alarm threshold and the number of warnings in the last 24 hours and 7 days."""
    return data.get("status")


def sensor_summary(data: PlantData, signal: str, window: str = "24h") -> dict:
    """Mean, minimum, maximum and latest value of one signal over the last 24 hours or 7 days.
    signal: tp2, tp3, h1, dvp, res, oil, cur (or plain names such as 'oil temperature').
    window: '24h' or '7d'."""
    key = SIGNAL_ALIASES.get(signal.strip().lower())
    if key is None:
        raise ToolError(f"unknown signal '{signal}'. Known: {', '.join(SIGNALS)}")
    if window not in ("24h", "7d"):
        raise ToolError("window must be '24h' or '7d'")
    s = data.get("sensors")[key]
    return {"signal": key, "name": SIGNALS[key], "unit": s["unit"], "window": window,
            **s[window], "latest": s["latest"]}


def alarm_list(data: PlantData, period: str = "7d") -> dict:
    """Alarms raised by the champion model in a period: '24h', '7d', '30d' or 'all'."""
    if period not in PERIODS:
        raise ToolError("period must be one of 24h, 7d, 30d, all")
    as_of = data.get("status")["as_of"]
    hours = PERIODS[period]
    rows = [a for a in data.get("alarms")
            if hours is None or 0 <= _hours_before(as_of, a["start"]) <= hours]
    return {"period": period, "count": len(rows),
            "alarms": [{k: a[k] for k in ("alarm_id", "start", "duration_minutes", "peak_score",
                                           "related_failure")} | {"top_signal": a["top_signals"][0]["words"] if a["top_signals"] else None}
                       for a in rows]}


def explain_alarm(data: PlantData, alarm_id: str) -> dict:
    """Why an alarm was raised: its top contributing signals (in units of the normal band's
    width) and similar past alarms with the same main signal."""
    a = next((x for x in data.get("alarms") if x["alarm_id"] == alarm_id.strip().upper()), None)
    if a is None:
        raise ToolError(f"no alarm with id {alarm_id}")
    return {k: a[k] for k in ("alarm_id", "start", "end", "duration_minutes", "peak_score",
                              "top_signals", "similar_alarms", "related_failure")}


def failure_history(data: PlantData) -> dict:
    """Failures reported by maintenance so far, with type, dates, whether an alarm came first
    and how many hours before the failure started (lead time)."""
    rows = data.get("failures")
    return {"count": len(rows), "failures": rows}


def quality_report(data: PlantData, day: str) -> dict:
    """Data-quality checks for one day (YYYY-MM-DD): minutes received, missing minutes and the
    result of each check."""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day.strip()):
        raise ToolError("day must be YYYY-MM-DD")
    q = data.get("quality").get(day.strip())
    if q is None:
        raise ToolError(f"no quality report for {day}")
    return {"day": day.strip(), **q}


def pipeline_status(data: PlantData) -> dict:
    """Freshness of each stage of the data pipeline: delay in minutes against its limit."""
    return data.get("pipeline")


def model_status(data: PlantData) -> dict:
    """The models in use: the champion that raises alarms and the challenger scored alongside
    it, their thresholds and the last promotion decision."""
    return data.get("models")


def _chunks(docs_dir: Path):
    for p in sorted(docs_dir.rglob("*.md")):
        text = p.read_text(encoding="utf-8")
        parts = re.split(r"\n(?=#{1,3} )", text)
        for part in parts:
            title = part.strip().splitlines()[0].lstrip("# ").strip() if part.strip() else p.stem
            yield {"source": str(p.relative_to(docs_dir.parent)).replace("\\", "/"), "title": title,
                   "text": part.strip()}


def runbook_search(data: PlantData, query: str) -> dict:
    """Search the platform's runbooks, model cards and dataset notes. Returns the best three
    passages with their source file. Use this for questions about concepts, procedures and
    how the platform works."""
    words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2]
    if not words:
        raise ToolError("query is empty")
    chunks = []
    for d in (data.docs_dir, *data.extra_docs):
        if Path(d).exists():
            chunks += list(_chunks(Path(d)))
    n = max(len(chunks), 1)
    df = {w: sum(1 for c in chunks if w in c["text"].lower()) for w in words}
    scored = []
    for c in chunks:
        t = c["text"].lower()
        s = sum(t.count(w) * math.log(1 + n / (1 + df[w])) for w in words)
        s += 2 * sum(1 for w in words if w in c["title"].lower())
        if s > 0:
            scored.append((s, c))
    top = [dict(c, text=c["text"][:1200]) for _, c in sorted(scored, key=lambda t: -t[0])[:3]]
    return {"query": query, "results": top}


def draft_work_order(data: PlantData, alarm_id: str, problem: str, suggested_action: str,
                     priority: str = "medium") -> dict:
    """Create a work-order draft for a person to approve or reject. Nothing is sent. The
    machine and the evidence are taken from the alarm; problem and action are short texts."""
    a = next((x for x in data.get("alarms") if x["alarm_id"] == alarm_id.strip().upper()), None)
    if a is None:
        raise ToolError(f"no alarm with id {alarm_id}")
    if priority not in PRIORITIES:
        raise ToolError("priority must be low, medium or high")
    problem, suggested_action = problem.strip()[:300], suggested_action.strip()[:300]
    if not problem or not suggested_action:
        raise ToolError("problem and suggested_action are required")
    return {"draft": True, "status": "waiting for approval", "machine": a["machine"],
            "machine_name": data.get("status")["machine_name"], "alarm_id": a["alarm_id"],
            "problem": problem, "suggested_action": suggested_action, "priority": priority,
            "evidence": {"alarm_start": a["start"], "duration_minutes": a["duration_minutes"],
                         "top_signals": [s["words"] for s in a["top_signals"]]}}


TOOLS = {f.__name__: f for f in (machine_status, sensor_summary, alarm_list, explain_alarm,
                                  failure_history, quality_report, pipeline_status, model_status,
                                  runbook_search, draft_work_order)}
