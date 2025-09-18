"""README tables generated from the result files, between markers.

  python -m sfm.docs.readme_tables          rewrite the tables in README.md
  python -m sfm.docs.readme_tables --check  fail if README.md differs from the result files

Markers: <!-- results:NAME --> ... <!-- /results:NAME -->
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
README = ROOT / "README.md"
R = ROOT / "results"
NAMES = {"rules": "Rules", "anomaly": "Anomaly model", "early": "Early warning"}
PRODUCTS = {"pcb1": "Circuit board (pcb1)", "capsules": "Capsules", "cashew": "Cashew"}


def _lead(h):
    if h is None:
        return "not warned"
    return f"{h:.1f} h before" if h >= 0 else f"{-h:.1f} h after start"


def maintenance() -> str:
    rows = ["| Approach | Test 2020: failures warned | Median lead time | False alarms per week (95% interval) | Test 2022: failures warned | False alarms per week |",
            "|---|---|---|---|---|---|"]
    t20 = json.loads((R / "maintenance" / "test2020.json").read_text())["approaches"]
    t22 = json.loads((R / "maintenance" / "test2022.json").read_text())["approaches"]
    for k, name in NAMES.items():
        a, b = t20[k], t22[k]
        lo, hi = a["false_alarms_per_week_interval_95"]
        med = "too few to tell" if a["median_lead_time_hours"] is None else _lead(a["median_lead_time_hours"])
        fa22 = f"{b['false_alarms_per_week']:.2f} ({b['false_alarms']} in {b['counted_weeks']:.1f} weeks)"
        rows.append(f"| {name} | {a['failures_warned']} of {a['failures_total']} | {med} | "
                    f"{a['false_alarms_per_week']:.2f} ({lo:.2f} to {hi:.2f}) | {b['failures_warned']} of {b['failures_total']} | {fa22} |")
    return "\n".join(rows)


def failures() -> str:
    rows = ["| Failure | Type | Rules | Anomaly model | Early warning |", "|---|---|---|---|---|"]
    for which in ("test2020", "test2022"):
        t = json.loads((R / "maintenance" / f"{which}.json").read_text())["approaches"]
        for i, pf in enumerate(t["rules"]["per_failure"]):
            cells = [_lead(t[k]["per_failure"][i]["lead_time_hours"]) if t[k]["per_failure"][i]["warned"] else "not warned"
                     for k in NAMES]
            rows.append(f"| {pf['id']} | {pf['type'].replace('_', ' ')} | " + " | ".join(cells) + " |")
    return "\n".join(rows)


def inspection() -> str:
    rows = ["| Product | Image AUROC | Pixel AUPRO (to 30% FPR) | Balanced: good parts rejected | Balanced: defects passed |",
            "|---|---|---|---|---|"]
    for p, name in PRODUCTS.items():
        r = json.loads((R / "inspection" / f"{p}.json").read_text())
        b = r["settings"]["balanced"]
        fr, mr = b["false_reject_rate"], b["miss_rate"]
        rows.append(f"| {name} | {r['image_auroc']:.3f} | {r['pixel_aupro_0.3']:.3f} | {fr['count']} of {fr['of']} | {mr['count']} of {mr['of']} |")
    return "\n".join(rows)


def agents() -> str:
    a = json.loads((R / "agents" / "assistant_eval.json").read_text())["by_kind"]
    s = json.loads((R / "audit" / "sample-plant.json").read_text())
    e = s["evaluation"]
    words = {"lay": "Everyday questions", "engineer": "Engineering questions",
             "refuse": "Must refuse or redirect", "work_order": "Work-order drafts (rule checks)"}
    rows = ["| Evaluation set | Result |", "|---|---|"]
    for k, w in words.items():
        v = a[k]
        gap = f" ({v['not_recorded']} more not yet recorded)" if v.get("not_recorded") else ""
        rows.append(f"| Assistant: {w} | {v['passed']} of {v['passed'] + v['failed']}{gap} |")
    rows.append(f"| Audit agent: planted problems found | {e['found']} of {e['seeded']} |")
    rows.append(f"| Audit agent: findings pointing to a planted problem | {e['correct_findings']} of {e['findings']} |")
    rows.append(f"| Audit agent: findings without evidence | {s['dropped_without_evidence']} (dropped by the validator) |")
    return "\n".join(rows)


def answer() -> str:
    t20 = json.loads((R / "maintenance" / "test2020.json").read_text())["approaches"]
    t22 = json.loads((R / "maintenance" / "test2022.json").read_text())["approaches"]
    r, a, e = t20["rules"], t20["anomaly"], t20["early"]
    leads = sorted(p["lead_time_hours"] for p in r["per_failure"] if p["warned"] and p["lead_time_hours"] > 0)
    lead_txt = " and ".join(f"{h:.0f}" for h in leads if h >= 1)
    short = [h for h in leads if h < 1]
    parts = [f"On the untouched 2020 test, fixed threshold rules on the compressor's own signals warned of "
             f"{r['failures_warned']} of {r['failures_total']} reported air leaks"]
    if lead_txt:
        parts.append(f", {lead_txt} hours ahead for {len([h for h in leads if h >= 1])} of them"
                     + (" and only minutes ahead for the other" if short else ""))
    parts.append(f", at {r['false_alarms_per_week']:.2f} false alarms per week. ")
    parts.append(f"An anomaly model warned of {a['failures_warned']} of {a['failures_total']} at "
                 f"{a['false_alarms_per_week']:.2f} false alarms per week, and an early-warning model trained "
                 f"on the single earlier failure warned of {e['failures_warned']} of {e['failures_total']}. ")
    r2, a2, e2 = t22["rules"], t22["anomaly"], t22["early"]
    warned22 = [p for x in (r2, a2, e2) for p in x["per_failure"] if p["warned"]]
    all_late = warned22 and all((p["lead_time_hours"] or 0) < 0 for p in warned22)
    oil_warned = any(p["warned"] for x in (r2, a2, e2) for p in x["per_failure"] if p["type"] == "oil_leak")
    no_fa = all(x["false_alarms"] == 0 for x in (r2, a2, e2))
    parts.append(f"On the second machine period (2022), the same frozen rules caught {r2['failures_warned']} of "
                 f"{r2['failures_total']} failures and the anomaly model {a2['failures_warned']} of {a2['failures_total']}"
                 + (", both only after the failure had started" if all_late else "")
                 + ("; nothing warned of the oil leak" if not oil_warned else "")
                 + (f", and no approach raised a false alarm in {r2['counted_weeks']:.0f} weeks. " if no_fa else ". "))
    parts.append("Early warning is possible for some failures, simple rules are hard to beat with so few "
                 "failures to learn from, and five failures are too few for firm rates.")
    return "".join(parts)


TABLES = {"answer": answer, "maintenance": maintenance, "failures": failures, "inspection": inspection, "agents": agents}


def render(text: str) -> str:
    for name, fn in TABLES.items():
        pat = re.compile(rf"(<!-- results:{name} -->\n)(?:.*?\n)?(<!-- /results:{name} -->)", re.DOTALL)
        body = fn()
        text = pat.sub(lambda m, body=body: m.group(1) + body + "\n" + m.group(2), text)
    return text


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--check", action="store_true")
    a = p.parse_args()
    text = README.read_text(encoding="utf-8")
    new = render(text)
    if a.check:
        if new != text:
            print("README tables differ from the result files; run python -m sfm.docs.readme_tables")
            sys.exit(1)
        print("README tables match the result files")
        return
    README.write_text(new, encoding="utf-8")
    print("README tables updated")


if __name__ == "__main__":
    main()
