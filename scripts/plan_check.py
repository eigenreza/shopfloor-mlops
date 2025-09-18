"""Plan the Terraform root in the current directory, print a secret-free summary and run the
cost guard on the plan. Apply only after this passes:

  python ../../../scripts/plan_check.py && terraform apply plan.tfplan

The cost guard runs with conftest if it is installed, otherwise in its container."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

POLICY = Path(__file__).resolve().parents[1] / "infra" / "policy"

subprocess.run(["terraform", "init", "-input=false"], check=True, stdout=subprocess.DEVNULL)
subprocess.run(["terraform", "plan", "-input=false", "-out=plan.tfplan"], check=True, stdout=subprocess.DEVNULL)
plan = subprocess.check_output(["terraform", "show", "-json", "plan.tfplan"])
Path("plan.json").write_bytes(plan)
subprocess.run([sys.executable, str(Path(__file__).with_name("plan_summary.py")), "plan.json"], check=True)
if shutil.which("conftest"):
    cmd = ["conftest", "test", "plan.json", "--policy", str(POLICY)]
else:
    cmd = ["docker", "run", "--rm", "-v", f"{Path.cwd()}:/project", "-v", f"{POLICY}:/policy",
           "-w", "/project", "openpolicyagent/conftest:v0.56.0", "test", "plan.json", "--policy", "/policy"]
code = subprocess.run(cmd).returncode
print(json.dumps({"cost_guard": "passed" if code == 0 else "failed"}))
sys.exit(code)
