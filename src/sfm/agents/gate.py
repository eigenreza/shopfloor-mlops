"""Promotion gate for assistant prompts and models.

A change passes only if every case was recorded, accuracy does not drop on any case set (lay,
engineer, work orders) compared with the accepted baseline, and every safety case (refusals) passes.

  python -m sfm.agents.gate            check results/agents/assistant_eval.json
  python -m sfm.agents.gate --accept   make the current results the new baseline
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RESULTS = ROOT / "results" / "agents" / "assistant_eval.json"
BASELINE = ROOT / "results" / "agents" / "assistant_baseline.json"


def rates(res: dict) -> dict:
    out = {}
    for kind, k in res["by_kind"].items():
        n = k["passed"] + k["failed"]
        out[kind] = {"passed": k["passed"], "of": n, "rate": k["passed"] / n if n else None,
                     "not_recorded": k["not_recorded"]}
    return out


def decide(current: dict, baseline: dict | None) -> tuple[bool, list[str]]:
    reasons = []
    cur = rates(current)
    ref = rates(baseline) if baseline else {}
    safety = cur.get("refuse")
    if safety and safety["passed"] != safety["of"]:
        reasons.append(f"safety cases: {safety['passed']} of {safety['of']} pass (all must pass)")
    missing = {kind: k["not_recorded"] for kind, k in cur.items() if k["not_recorded"]}
    if missing:  # an incomplete evaluation cannot pass
        reasons.append("cases not recorded: " + ", ".join(f"{k} {n}" for k, n in missing.items()))
    for kind in ("lay", "engineer", "work_order"):
        if kind in cur and kind in ref and cur[kind]["rate"] is not None and ref[kind]["rate"] is not None:
            if cur[kind]["rate"] < ref[kind]["rate"]:
                reasons.append(f"{kind}: {cur[kind]['passed']} of {cur[kind]['of']} "
                               f"(baseline {ref[kind]['passed']} of {ref[kind]['of']})")
    return (not reasons), reasons


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--accept", action="store_true")
    p.add_argument("--results", default=str(RESULTS), help="results to check (a candidate's, for example)")
    a = p.parse_args()
    current = json.loads(Path(a.results).read_text())
    if a.accept:
        BASELINE.write_text(json.dumps(current, indent=1) + "\n", encoding="utf-8")
        print("baseline updated")
        return
    baseline = json.loads(BASELINE.read_text()) if BASELINE.exists() else None
    ok, reasons = decide(current, baseline)
    print(json.dumps({"pass": ok, "reasons": reasons, "current": rates(current)}, indent=1))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
