"""Explanations of alarms and the check against the failure type, plus the value estimate.

Top contributing signals per alarm:
- Rules: band exceedance per signal (in units of the band's width).
- Early warning: SHAP values from the gradient-boosting model, summed per signal.
- Anomaly model: robust deviation of each feature from the training median (in units of the
  interquartile range), summed per signal; used as the equivalent of SHAP for the isolation
  forest.

Check (frozen rule): an air leak should involve pressures or compressor duty; an oil leak
should involve oil temperature or oil level.

Value estimate (assumptions stated and adjustable): yearly value = warned failures x cost of an
unplanned stop (half if the warning came less than the planning time ahead) minus false
alarms x cost of a false call-out, scaled from the test period to a year.

Run: python -m sfm.ml.explain
"""

from __future__ import annotations

import json

import joblib
import numpy as np
import pandas as pd

from sfm.features.sql import feature_names
from sfm.ml.maintenance_eval import MODELS, RESULTS, load_features

AIR = {"tp2", "tp3", "h1", "dvp", "res", "duty", "comp", "cur", "mpg", "lps"}
OIL = {"oil", "oil level"}
WORDS = {"tp2": "compressor pressure", "tp3": "panel pressure", "h1": "separator filter pressure",
         "dvp": "dryer tower pressure drop", "res": "reservoir pressure", "oil": "oil temperature",
         "cur": "motor current", "duty": "compressor duty (loaded time and starts)",
         "comp": "intake valve switching", "mpg": "start-under-load signal", "lps": "low-pressure switch",
         "psw": "dryer pressure switch", "tow": "tower switching", "oil level": "oil level"}
ASSUMPTIONS = {"cost_unplanned_stop_nok": 40000, "cost_false_callout_nok": 2500,
               "planning_hours_needed": 2.0}


def signal_of(feature: str) -> str | None:
    if feature.startswith(("loaded_share", "load_starts", "loaded_period", "start_interval")):
        return "duty"
    if feature.startswith("oil_low_share"):
        return "oil level"
    if feature.startswith("lps_share"):
        return "lps"
    if feature.startswith("coverage"):
        return None
    if feature.endswith("_mean") and "_" not in feature[:-5]:
        return feature[:-5]  # minute means used by Rules
    if feature == "loaded_share_60":
        return "duty"
    return feature.split("_")[0]


def per_signal(values: dict[str, float]) -> list[tuple[str, float]]:
    agg: dict[str, float] = {}
    for f, v in values.items():
        s = signal_of(f)
        if s is not None:
            agg[s] = agg.get(s, 0.0) + float(v)
    return sorted(agg.items(), key=lambda t: -t[1])


def contributions(name: str, model, rows: pd.DataFrame, reference: pd.DataFrame) -> list[tuple[str, float]]:
    if name == "rules":
        c = model.contributions(rows).mean()
        return per_signal({k: v for k, v in c.items()})
    if name == "early":
        sh = model.contributions(rows)[:, :-1]  # last column is the bias
        mean = np.abs(sh).mean(axis=0)
        return per_signal(dict(zip(feature_names(), mean)))
    med = reference[feature_names()].median()
    iqr = (reference[feature_names()].quantile(0.75) - reference[feature_names()].quantile(0.25)).replace(0, 1)
    dev = ((rows[feature_names()] - med).abs() / iqr).mean()
    return per_signal(dev.to_dict())


def explanation_check(which: str) -> list[dict]:
    res = json.loads((RESULTS / f"{which}.json").read_text())
    feats = load_features("metropt3" if which == "test2020" else "metropt2")
    reference = load_features("metropt3")
    reference = reference[(reference.index >= "2020-02-01") & (reference.index < "2020-04-01")]
    out = []
    for name, r in res["approaches"].items():
        model = joblib.load(MODELS / f"{name}.joblib")
        for pf in r["per_failure"]:
            if not pf["warned"]:
                continue
            first = next(a for a in r["alarms"] if a["start"] == pf["first_alarm"][:16])
            rows = feats.loc[pd.Timestamp(first["start"]):pd.Timestamp(first["end"])]
            top = [s for s, v in contributions(name, model, rows, reference)[:3] if v > 0]
            expect = AIR if pf["type"] == "air_leak" else OIL
            out.append({"set": which, "approach": name, "failure": pf["id"], "type": pf["type"],
                        "first_alarm": first["start"], "top_signals": [WORDS.get(s, s) for s in top],
                        "consistent": bool(set(top) & expect)})
    return out


def value_estimate(a: dict = ASSUMPTIONS) -> dict:
    out = {"assumptions": a, "approaches": {}}
    for which in ("test2020", "test2022"):
        res = json.loads((RESULTS / f"{which}.json").read_text())
        for name, r in res["approaches"].items():
            warned_value = 0.0
            for pf in r["per_failure"]:
                if pf["warned"]:
                    full = (pf["lead_time_hours"] or 0) >= a["planning_hours_needed"]
                    warned_value += a["cost_unplanned_stop_nok"] * (1.0 if full else 0.5)
            cost = r["false_alarms"] * a["cost_false_callout_nok"]
            weeks = r["counted_weeks"]
            yearly = (warned_value - cost) * 52.0 / weeks if weeks else None
            out["approaches"].setdefault(name, {})[which] = {
                "warned_value_nok": warned_value, "false_alarm_cost_nok": cost,
                "counted_weeks": weeks, "net_nok_per_year": yearly}
    return out


def main() -> None:
    checks = explanation_check("test2020") + explanation_check("test2022")
    (RESULTS / "explanations.json").write_text(json.dumps(checks, indent=1) + "\n", encoding="utf-8")
    (RESULTS / "value.json").write_text(json.dumps(value_estimate(), indent=1) + "\n", encoding="utf-8")
    for c in checks:
        print(c["set"], c["approach"], c["failure"], c["type"], c["top_signals"], c["consistent"])


if __name__ == "__main__":
    main()
