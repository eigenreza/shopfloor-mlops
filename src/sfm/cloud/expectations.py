"""Great Expectations suite run on every telemetry batch before it enters the lakehouse.

The batch is flattened to one row per message. The suite checks physically plausible ranges,
internal consistency (min <= mean <= max, min <= last <= max), digital shares between 0 and 1,
sample counts, and that no minute appears twice. Failures are mapped back to the messages
that caused them, so a quarantine report names each one.
"""

from __future__ import annotations

import os
from functools import lru_cache

# No usage analytics leave the process.
os.environ.setdefault("GX_ANALYTICS_ENABLED", "False")

import great_expectations as gx
import pandas as pd

SUITE_NAME = "telemetry_landing_v1"

# Plausible ranges per analog signal (short keys). Outside means a broken sensor or message.
RANGES = {
    "tp2": (-1.0, 12.0),
    "tp3": (-1.0, 12.0),
    "h1": (-1.0, 12.0),
    "dvp": (-1.0, 12.0),
    "res": (-1.0, 12.0),
    "oil": (-20.0, 120.0),
    "cur": (-0.5, 15.0),
}
DIGITAL = ["comp", "dve", "tow", "mpg", "lps", "psw", "olv", "cau"]


def flatten(messages: list[dict]) -> pd.DataFrame:
    rows = []
    for m in messages:
        r = {"seq": m["seq"], "dev": m["dev"], "t": m["t"], "n": m["n"]}
        for k, v in m["a"].items():
            r[f"{k}_mean"], r[f"{k}_min"], r[f"{k}_max"], r[f"{k}_last"] = v
        for k, v in m["d"].items():
            r[f"{k}_share"], r[f"{k}_changes"] = v
        rows.append(r)
    df = pd.DataFrame(rows)
    for k in RANGES:
        for st in ("mean", "min", "max", "last"):
            if f"{k}_{st}" not in df:
                df[f"{k}_{st}"] = float("nan")
    for k in DIGITAL:
        if f"{k}_share" not in df:
            df[f"{k}_share"] = float("nan")
    df["dev_minute"] = df["dev"] + "|" + df["t"]
    return df


def _suite() -> gx.ExpectationSuite:
    E = gx.expectations
    s = gx.ExpectationSuite(name=SUITE_NAME)
    s.add_expectation(E.ExpectColumnValuesToBeUnique(column="dev_minute",
                                                     meta={"check": "uniqueness", "signal": "minute"}))
    s.add_expectation(E.ExpectColumnValuesToBeBetween(column="n", min_value=1, max_value=120,
                                                      meta={"check": "range", "signal": "samples"}))
    for k, (lo, hi) in RANGES.items():
        for st in ("min", "max"):
            s.add_expectation(E.ExpectColumnValuesToBeBetween(
                column=f"{k}_{st}", min_value=lo, max_value=hi, mostly=1.0,
                meta={"check": "range", "signal": k,
                      "text": f"{k}: outside plausible range {lo}..{hi}"}))
        for st in ("mean", "last"):
            s.add_expectation(E.ExpectColumnPairValuesAToBeGreaterThanB(
                column_A=f"{k}_{st}", column_B=f"{k}_min", or_equal=True, ignore_row_if="either_value_is_missing",
                meta={"check": "consistency", "signal": k,
                      "text": f"{k}: mean and last must lie between min and max"}))
            s.add_expectation(E.ExpectColumnPairValuesAToBeGreaterThanB(
                column_A=f"{k}_max", column_B=f"{k}_{st}", or_equal=True, ignore_row_if="either_value_is_missing",
                meta={"check": "consistency", "signal": k,
                      "text": f"{k}: mean and last must lie between min and max"}))
    for k in DIGITAL:
        s.add_expectation(E.ExpectColumnValuesToBeBetween(
            column=f"{k}_share", min_value=0, max_value=1,
            meta={"check": "range", "signal": k, "text": f"{k}: share outside 0..1"}))
    return s


@lru_cache(maxsize=1)
def _validation():
    from great_expectations.data_context.types.base import ProgressBarsConfig

    ctx = gx.get_context(mode="ephemeral")
    ctx.variables.progress_bars = ProgressBarsConfig(globally=False)
    ds = ctx.data_sources.add_pandas("landing")
    asset = ds.add_dataframe_asset("telemetry_batch")
    bd = asset.add_batch_definition_whole_dataframe("batch")
    suite = ctx.suites.add(_suite())
    return ctx.validation_definitions.add(
        gx.ValidationDefinition(data=bd, suite=suite, name="telemetry_landing"))


def validate(messages: list[dict]) -> dict:
    """Run the suite. Returns per-message failure reasons and a summary for reports."""
    df = flatten(messages)
    res = _validation().run(batch_parameters={"dataframe": df},
                            result_format={"result_format": "COMPLETE"})
    failures: dict[int, list[tuple[str, str]]] = {}
    failed_expectations = []
    for r in res.results:
        if r.success:
            continue
        meta = r.expectation_config.meta or {}
        failed_expectations.append(r.expectation_config.type)
        idx = r.result.get("unexpected_index_list") or []
        for i in idx:
            row = i if isinstance(i, int) else i.get("index", i)
            seq = int(df.iloc[int(row)]["seq"]) if not isinstance(row, dict) else None
            text = meta.get("text") or ("duplicate minute" if meta.get("check") == "uniqueness"
                                        else r.expectation_config.type)
            failures.setdefault(seq, []).append((meta.get("check", "other"), text))
    stats = res.statistics
    return {
        "suite": SUITE_NAME,
        "success": bool(res.success),
        "evaluated_expectations": int(stats["evaluated_expectations"]),
        "successful_expectations": int(stats["successful_expectations"]),
        "failed_expectations": sorted(set(failed_expectations)),
        "failures_by_seq": failures,
    }
