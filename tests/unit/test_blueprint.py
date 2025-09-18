"""The blueprint is in step with this repository, instantiates, and its own tests pass."""

import json
import subprocess
import sys

import pytest

from sfm.blueprint import ROOT, differences

copier = pytest.importorskip("copier")


def test_shared_files_are_in_step():
    assert differences() == [], "run: python -m sfm.blueprint"


def test_instantiate_and_run_generated_tests(tmp_path):
    out = tmp_path / "bottling-line"
    copier.run_copy(str(ROOT / "blueprint"), str(out), defaults=True, unsafe=False, quiet=True,
                    data={"plant_name": "Bottling line", "machines": "filler-1, capper-2",
                          "analog_signals": "pressure:bar,motor_current:A,flow:l/min",
                          "environments": "dev,test,prod"})
    assert (out / "infra" / "policy" / "cost_guard.rego").exists()
    assert (out / "infra" / "modules" / "key_vault" / "main.tf").exists()
    schema = json.loads((out / "contracts" / "telemetry.v1.schema.json").read_text())
    assert schema["properties"]["dev"]["enum"] == ["filler-1", "capper-2"]
    assert set(schema["properties"]["a"]["properties"]) == {"pressure", "motor_current", "flow"}
    bundle = (out / "databricks.yml").read_text()
    assert "bottling_line_prod" in bundle and "bottling_line_dev" in bundle
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(out / "tests")],
                       capture_output=True, text=True, cwd=out)
    assert r.returncode == 0, r.stdout + r.stderr
