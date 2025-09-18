"""Checks on the built site data before it is published."""

import hashlib
import json
import math
import os
from pathlib import Path

import pytest

DATA = Path(os.environ.get("SFM_SITE_DATA", Path(__file__).resolve().parents[2] / "web" / "public" / "data"))
REQUIRED = ["overview/status.json", "overview/health_7d.json", "health/details.json",
            "inspection/pcb1.json", "inspection/capsules.json", "inspection/cashew.json",
            "platform/pipelines.json", "platform/slos.json", "platform/models.json",
            "assistant/details.json", "catalog/index.json"]

pytestmark = pytest.mark.skipif(not (DATA / "manifest.json").exists(), reason="no built site data")


@pytest.fixture(scope="module")
def manifest():
    return json.loads((DATA / "manifest.json").read_text())


def test_every_file_matches_the_manifest(manifest):
    for name, meta in manifest["files"].items():
        data = (DATA / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == meta["sha256"], name
        assert len(data) == meta["bytes"], name


def test_required_files_present(manifest):
    assert set(REQUIRED) <= set(manifest["files"])


def _walk(o, path=""):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from _walk(v, f"{path}.{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from _walk(v, f"{path}[{i}]")
    else:
        yield path, o


def test_no_nan_or_infinity(manifest):
    for name in manifest["files"]:
        if not name.endswith(".json"):
            continue
        text = (DATA / name).read_text()
        assert "NaN" not in text and "Infinity" not in text, name
        for path, v in _walk(json.loads(text)):
            if isinstance(v, float):
                assert math.isfinite(v), f"{name}{path}"


def test_status_values_are_valid():
    s = json.loads((DATA / "overview" / "status.json").read_text())
    assert s["state"] in {"normal", "warning", "alarm"}
    assert s["warnings_24h"] >= 0 and s["warnings_7d"] >= s["warnings_24h"]
    assert s["replay_cycle"] >= 1


def test_comparison_tables_are_consistent():
    for period in ("7d", "30d", "test2020", "test2022"):
        t = json.loads((DATA / "health" / f"{period}_table.json").read_text())
        for r in t["rows"].values():
            assert 0 <= r["warned"] <= r["of"]
            if r["false_alarms_per_week"] is not None:
                assert r["false_alarms_per_week"] >= 0


def test_inspection_settings_have_reasons_when_unavailable():
    for p in ("pcb1", "capsules", "cashew"):
        d = json.loads((DATA / "inspection" / f"{p}.json").read_text())
        assert len(d["gallery"]) == 12
        for s in d["settings"].values():
            assert s["available"] or s["reason"]
