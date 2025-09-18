"""Runs a plan of the current directory; any planned change means the infrastructure drifted
from the code. Prints the changed addresses only (never values) and fails on drift."""
import json
import subprocess
import sys

subprocess.run(["terraform", "init", "-input=false"], check=True, stdout=subprocess.DEVNULL)
code = subprocess.run(["terraform", "plan", "-input=false", "-lock=false", "-detailed-exitcode",
                       "-out=drift.tfplan"], stdout=subprocess.DEVNULL).returncode
if code == 0:
    print("No drift.")
    sys.exit(0)
if code != 2:
    sys.exit(code)
plan = json.loads(subprocess.check_output(["terraform", "show", "-json", "drift.tfplan"]))
for rc in plan.get("resource_changes", []):
    if rc["change"]["actions"] != ["no-op"]:
        print("drift:", "/".join(rc["change"]["actions"]), rc["address"])
sys.exit(1)
