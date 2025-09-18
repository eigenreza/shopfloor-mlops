"""Records what is deployed in an environment: bundle version, image digest, model and prompt
versions. Keeps a rolling 60 days of history in results/deployments.json (published).

Run: python -m sfm.ops.record_deployment --env dev [--image-digest sha256:...]
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PATH = ROOT / "data" / "work" / "state" / "deployments.json"


def code_version() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                                       stderr=subprocess.DEVNULL, text=True).strip()
    except Exception:
        h = hashlib.sha256()
        for p in sorted((ROOT / "src").rglob("*.py")) + sorted((ROOT / "databricks").rglob("*")):
            if p.is_file():
                h.update(p.read_bytes())
        return "src-" + h.hexdigest()[:10]


def record(env: str, ref: str | None, image_digest: str | None) -> dict:
    doc = json.loads(PATH.read_text()) if PATH.exists() else {"environments": {}, "history": []}
    alias_file = ROOT / "data" / "work" / "state" / "aliases.json"
    aliases = json.loads(alias_file.read_text()) if alias_file.exists() else {}

    def cur(model, alias):
        h = aliases.get(model, {}).get(alias, [])
        return h[-1]["version"] if h else None

    now = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    version = (ROOT / "pyproject.toml").read_text().split('version = "')[1].split('"')[0]
    entry = {"bundle": f"{version}+{ref or code_version()}",
             "image": (image_digest or "not built")[:19],
             "models": {"Maintenance champion": f"v{cur('maintenance_model', 'champion')}",
                        "Maintenance challenger": f"v{cur('maintenance_model', 'challenger')}",
                        "Inspection": f"v{cur('inspection_model', 'champion')}"},
             "prompts": {"Assistant prompt": f"v{cur('sfm_assistant_system', 'production')}",
                         "Audit prompt": f"v{cur('sfm_audit_system', 'production')}"},
             "at": now}
    doc["environments"][env] = entry
    doc["history"] = [h for h in doc["history"]
                      if dt.datetime.fromisoformat(h["at"].replace("Z", "+00:00")) >
                      dt.datetime.now(dt.UTC) - dt.timedelta(days=60)] + [{"env": env, **entry}]
    drills = ROOT / "results" / "registry" / "drills.json"
    if drills.exists():
        d = json.loads(drills.read_text())
        doc["rollback_drill"] = {"what": f"model alias moved back from v{d['model']['mistaken']} to "
                                         f"v{d['model']['rolled_back_to']}; prompt alias moved back from "
                                         f"v{d['prompt']['candidate']} to v{d['prompt']['rolled_back_to']}",
                                 "result": "passed" if d["passed"] else "failed", "at": now}
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    return entry


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--env", default="prod")
    p.add_argument("--ref", default=None)
    p.add_argument("--image-digest", default=None)
    a = p.parse_args()
    print(json.dumps(record(a.env, a.ref, a.image_digest), indent=1))


if __name__ == "__main__":
    main()
