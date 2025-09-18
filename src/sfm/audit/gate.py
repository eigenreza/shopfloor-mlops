"""Audit check for CI.

- Sample plant (default): the recorded audit must have no finding without evidence and must
  cover at least 90% of the planted problems.
- This repository (--repo . --skip-examples --fail-on-new-high): any high-severity checker
  result not in the accepted list (results/audit/accepted.json, each with its reason) fails.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from sfm.audit.checkers import collect

ROOT = Path(__file__).resolve().parents[3]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--repo", default=None)
    p.add_argument("--skip-examples", action="store_true")
    p.add_argument("--fail-on-new-high", action="store_true")
    p.add_argument("--min-recall", type=float, default=0.9)
    a = p.parse_args()
    if a.repo is None:
        r = json.loads((ROOT / "results" / "audit" / "sample-plant.json").read_text())
        e = r["evaluation"]
        ok = r["dropped_without_evidence"] == 0 and e["recall"] >= a.min_recall
        print(json.dumps({"pass": ok, "recall": e["recall"], "precision": e["precision"],
                          "dropped_without_evidence": r["dropped_without_evidence"]}, indent=1))
        sys.exit(0 if ok else 1)
    ev = collect(Path(a.repo), skip_examples=a.skip_examples)
    accepted_path = ROOT / "results" / "audit" / "accepted.json"
    accepted = json.loads(accepted_path.read_text())["accepted"] if accepted_path.exists() else []
    keys = {(x["file"], x["category"]) for x in accepted}
    new_high = [x for x in ev if x["severity_hint"] == "high" and (x["file"], x["category"]) not in keys]
    print(json.dumps({"checker_results": len(ev), "new_high": new_high}, indent=1))
    sys.exit(1 if (a.fail_on_new_high and new_high) else 0)


if __name__ == "__main__":
    main()
