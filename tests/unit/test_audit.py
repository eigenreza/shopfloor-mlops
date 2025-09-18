"""Audit: checkers find every planted problem; the validator drops unsupported findings."""

import json
from pathlib import Path

from sfm.audit.agent import score_against_seeded, validate
from sfm.audit.checkers import collect

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "examples" / "sample-plant"


def test_checkers_cover_every_planted_problem():
    ev = collect(SAMPLE)
    seeded = json.loads((ROOT / "tests" / "agents" / "audit_seeded.json").read_text())["issues"]
    assert len(seeded) >= 20
    cats = {(e["file"], e["category"]) for e in ev}
    assert [s["id"] for s in seeded if (s["file"], s["category"]) not in cats] == []
    assert all(e["id"].startswith("E-") for e in ev)


def test_validator_drops_findings_without_valid_evidence():
    ev = [{"id": "E-01", "file": "a.tf", "line": 3, "checker": "terraform", "category": "state",
           "message": "m"}]
    report = {"findings": [
        {"evidence": ["E-01"], "title": "Local state", "severity": "high", "impact": "i", "fix": "f"},
        {"evidence": ["E-99"], "title": "Invented", "severity": "high", "impact": "i", "fix": "f"},
        {"evidence": [], "title": "No evidence", "severity": "low", "impact": "i", "fix": "f"},
        {"evidence": ["E-01", "E-77"], "title": "Half invented", "severity": "low", "impact": "i", "fix": "f"},
    ]}
    kept, dropped = validate(report, ev)
    assert [f["title"] for f in kept] == ["Local state"]
    assert dropped == 3
    assert kept[0]["locations"][0] == {"file": "a.tf", "line": 3, "checker": "terraform", "message": "m"}


def test_scoring_against_planted_problems():
    ev = [{"id": "E-01", "file": "x", "category": "c1"}, {"id": "E-02", "file": "y", "category": "c9"}]
    seeded = [{"id": "S1", "file": "x", "category": "c1"}, {"id": "S2", "file": "z", "category": "c2"}]
    s = score_against_seeded(ev, [{"evidence": ["E-01"]}, {"evidence": ["E-02"]}], seeded)
    assert s["found"] == 1 and s["recall"] == 0.5 and s["precision"] == 0.5 and s["missed"] == ["S2"]


def test_this_repository_has_no_secret_or_exposure_findings():
    ev = collect(ROOT, skip_examples=True)
    accepted = json.loads((ROOT / "results" / "audit" / "accepted.json").read_text())["accepted"]
    keys = {(a["file"], a["category"]) for a in accepted}
    assert all(a["reason"] for a in accepted)
    serious = [e for e in ev if e["category"] not in ("no-runbook", "no-alerting")
               and (e["file"], e["category"]) not in keys]
    assert serious == [], serious
