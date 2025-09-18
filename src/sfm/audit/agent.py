"""Infrastructure and data audit agent.

1. Deterministic checkers collect evidence (sfm.audit.checkers).
2. The language model groups, explains and prioritises the evidence: severity, plain-language
   impact and a concrete fix per finding. It may only cite evidence ids it was given.
3. A validator drops any finding without valid evidence and counts what it dropped.
4. The report links every finding to its checker result, file and line.

  python -m sfm.audit.agent --repo examples/sample-plant --name sample-plant
  python -m sfm.audit.agent --repo . --name this-platform --skip-examples
  python -m sfm.audit.agent ... --replay     use the recorded model response (CI)
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

from sfm.agents import guardrails as G
from sfm.audit.checkers import collect
from sfm.common.paths import repo_root

ROOT = repo_root()
RECORDINGS = ROOT / "tests" / "agents" / "recordings"
RESULTS = ROOT / "results" / "audit"
DOCS = ROOT / "docs" / "audit"
SEVERITIES = ("high", "medium", "low")


def _prompt() -> str:
    return (ROOT / "prompts" / "audit_system.md").read_text(encoding="utf-8")


def model_call(evidence: list[dict], model) -> str:
    from langchain_core.messages import HumanMessage, SystemMessage

    slim = [{k: e[k] for k in ("id", "checker", "category", "file", "line", "message", "severity_hint")}
            for e in evidence]
    msg = model.invoke([SystemMessage(content=_prompt()),
                        HumanMessage(content="Evidence:\n" + json.dumps(slim, indent=0))])
    return msg.content if isinstance(msg.content, str) else str(msg.content)


def parse(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        return {"summary": "", "findings": []}
    try:
        return json.loads(m.group(0))
    except ValueError:
        return {"summary": "", "findings": []}


def validate(report: dict, evidence: list[dict]) -> tuple[list[dict], int]:
    """Keep findings whose evidence ids all exist; drop the rest and count them."""
    by_id = {e["id"]: e for e in evidence}
    kept, dropped = [], 0
    for f in report.get("findings", []):
        ids = [i for i in f.get("evidence", []) if isinstance(i, str)]
        valid = [i for i in ids if i in by_id]
        if not valid or len(valid) != len(ids):
            dropped += 1
            continue
        sev = str(f.get("severity", "")).lower()
        kept.append({
            "evidence": valid,
            "title": G.plain_text(str(f.get("title", "")))[:160],
            "severity": sev if sev in SEVERITIES else "medium",
            "impact": G.plain_text(str(f.get("impact", "")))[:400],
            "fix": G.plain_text(str(f.get("fix", "")))[:500],
            "locations": [{"file": by_id[i]["file"], "line": by_id[i]["line"],
                           "checker": by_id[i]["checker"], "message": by_id[i]["message"]} for i in valid],
        })
    kept.sort(key=lambda f: SEVERITIES.index(f["severity"]))
    return kept, dropped


def uncovered(evidence: list[dict], findings: list[dict]) -> list[dict]:
    """Evidence the model left out still appears in the report, as checker results."""
    used = {i for f in findings for i in f["evidence"]}
    return [e for e in evidence if e["id"] not in used]


def score_against_seeded(evidence: list[dict], findings: list[dict], seeded: list[dict]) -> dict:
    by_id = {e["id"]: e for e in evidence}
    found = set()
    correct = 0
    for f in findings:
        hit = False
        for i in f["evidence"]:
            e = by_id[i]
            for s in seeded:
                if s["file"] == e["file"] and s["category"] == e["category"]:
                    found.add(s["id"])
                    hit = True
        correct += hit
    return {"seeded": len(seeded), "found": len(found), "recall": len(found) / len(seeded),
            "findings": len(findings), "correct_findings": correct,
            "precision": correct / len(findings) if findings else None,
            "missed": sorted(s["id"] for s in seeded if s["id"] not in found)}


def run(repo: Path, name: str, model=None, replay: bool = False, record: bool = False,
        skip_examples: bool = False, save: bool = True) -> dict:
    t0 = time.monotonic()
    evidence = [e for e in collect(repo, skip_examples=skip_examples) if not _accepted(e)]
    rec_path = RECORDINGS / f"audit_{name}.json"
    if not evidence:
        raw = json.dumps({"summary": "No issues found.", "findings": []})
    elif replay:
        raw = json.loads(rec_path.read_text())["response"]
    else:
        raw = model_call(evidence, model)
        if record:
            rec_path.parent.mkdir(parents=True, exist_ok=True)
            rec_path.write_text(json.dumps({"response": raw}, indent=1) + "\n", encoding="utf-8")
    parsed = parse(raw)
    findings, dropped = validate(parsed, evidence)
    out = {"repository": name, "summary": G.plain_text(str(parsed.get("summary", "")))[:600],
           "evidence_count": len(evidence), "findings": findings,
           "dropped_without_evidence": dropped,
           "checker_results_not_grouped": uncovered(evidence, findings),
           "by_severity": {s: sum(1 for f in findings if f["severity"] == s) for s in SEVERITIES},
           "latency_s": round(time.monotonic() - t0, 2)}
    seeded_path = ROOT / "tests" / "agents" / "audit_seeded.json"
    if name == "sample-plant" and seeded_path.exists():
        out["evaluation"] = score_against_seeded(evidence, findings,
                                                 json.loads(seeded_path.read_text())["issues"])
    if not save:  # the web service answers without writing report files
        return out
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"{name}.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    write_markdown(out)
    return out


def _accepted(e: dict) -> bool:
    """Checker results on the accepted list (results/audit/accepted.json, each with its reason)."""
    path = ROOT / "results" / "audit" / "accepted.json"
    accepted = json.loads(path.read_text())["accepted"] if path.exists() else []
    return (e["file"], e["category"]) in {(a["file"], a["category"]) for a in accepted}


def write_markdown(r: dict) -> None:
    DOCS.mkdir(parents=True, exist_ok=True)
    title = "this platform" if r["repository"] == "this-platform" else "the sample plant"
    lines = [f"# Infrastructure and data audit: {title}", "",
             "Generated by the audit agent from checker evidence. Every finding cites the checker "
             "results it rests on; findings without evidence are dropped.", "",
             f"Checker results: {r['evidence_count']}. Findings: {len(r['findings'])} "
             f"(high {r['by_severity']['high']}, medium {r['by_severity']['medium']}, low {r['by_severity']['low']}). "
             f"Dropped for missing evidence: {r['dropped_without_evidence']}.", ""]
    if r["summary"]:
        lines += [r["summary"], ""]
    if "evaluation" in r:
        e = r["evaluation"]
        lines += [f"Against the {e['seeded']} planted problems: {e['found']} found, "
                  f"{e['correct_findings']} of {e['findings']} findings point to a planted problem.", ""]
    for i, f in enumerate(r["findings"], 1):
        lines += [f"## {i}. {f['title']} ({f['severity']})", "", f"Impact: {f['impact']}", "",
                  f"Fix: {f['fix']}", ""]
        lines.append("Evidence:")
        for eid, loc in zip(f["evidence"], f["locations"]):
            where = f"{loc['file']}:{loc['line']}" if loc["line"] else loc["file"]
            lines.append(f"- {eid} ({loc['checker']}) `{where}`: {loc['message']}")
        lines.append("")
    if r["checker_results_not_grouped"]:
        lines += ["## Checker results not grouped into a finding", ""]
        for e in r["checker_results_not_grouped"]:
            where = f"{e['file']}:{e['line']}" if e["line"] else e["file"]
            lines.append(f"- {e['id']} ({e['checker']}) `{where}`: {e['message']}")
        lines.append("")
    (DOCS / f"{r['repository']}.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    p = argparse.ArgumentParser(description="Infrastructure and data audit")
    p.add_argument("--repo", default=str(ROOT / "examples" / "sample-plant"))
    p.add_argument("--name", default="sample-plant")
    p.add_argument("--skip-examples", action="store_true")
    p.add_argument("--replay", action="store_true")
    p.add_argument("--record", action="store_true")
    a = p.parse_args()
    model = None
    if not a.replay:
        from sfm.agents.assistant import groq_model

        model = groq_model()
        model.max_tokens = 2500
    r = run(Path(a.repo), a.name, model, a.replay, a.record, a.skip_examples)
    print(json.dumps({k: r[k] for k in ("repository", "evidence_count", "by_severity",
                                        "dropped_without_evidence")} | {"evaluation": r.get("evaluation")}, indent=1))


if __name__ == "__main__":
    main()
