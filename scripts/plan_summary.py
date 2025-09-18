"""Short, secret-free summary of a Terraform plan JSON for the run summary."""
import json
import sys
from collections import Counter

plan = json.load(open(sys.argv[1]))
changes = Counter()
rows = []
for rc in plan.get("resource_changes", []):
    acts = "/".join(a for a in rc["change"]["actions"] if a != "no-op")
    if acts:
        changes[acts] += 1
        rows.append(f"| {acts} | {rc['type']} | {rc['address']} |")
print("### Terraform plan\n")
print(", ".join(f"{v} to {k}" for k, v in changes.items()) or "No changes.")
if rows:
    print("\n| action | type | address |\n|---|---|---|")
    print("\n".join(rows[:100]))
