"""Keeps the blueprint's shared files in step with this repository.

  python -m sfm.blueprint          copy the shared files into blueprint/template
  python -m sfm.blueprint --check  fail if any copy differs
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "blueprint" / "template"
SHARED = [
    "infra/modules/azure_platform/main.tf",
    "infra/modules/databricks_env/main.tf",
    "infra/modules/github_repo/main.tf",
    "infra/modules/azure_identity/main.tf",
    "infra/policy/cost_guard.rego",
    "infra/policy/cost_guard_test.rego",
    "docs/discovery-template.md",
    "docs/glossary.md",
]


def differences() -> list[str]:
    out = []
    for rel in SHARED:
        a, b = ROOT / rel, TEMPLATE / rel
        if not b.exists() or a.read_bytes() != b.read_bytes():
            out.append(rel)
    return out


def sync() -> None:
    for rel in SHARED:
        dst = TEMPLATE / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dst)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--check", action="store_true")
    a = p.parse_args()
    if a.check:
        diff = differences()
        print("blueprint in step" if not diff else f"out of step: {diff}")
        sys.exit(1 if diff else 0)
    sync()
    print(f"synced {len(SHARED)} files")


if __name__ == "__main__":
    main()
