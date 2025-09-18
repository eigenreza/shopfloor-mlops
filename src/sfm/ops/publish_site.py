"""Builds every data file the static site reads and publishes it with a checksum manifest.

Local mode (default) reads the result files, frozen scores and the local run log; the cloud
publish reads the same structures from the gold tables. Missing inputs are published as "no
data yet", never as zeros.

Run: python -m sfm.ops.publish_site --out web/public/data [--now 2026-11-22T12:00:00Z]
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

from sfm.common.replay import ReplayClock
from sfm.monitoring.drift import drift_level, psi
from sfm.monitoring.promotion import decide_promotion
from sfm.monitoring.slo import SLOS, evaluate_slo, hourly_delay
from sfm.ops import site_health as H
from sfm.ops import site_inspection as I
from sfm.publish.snapshot import Snapshot, publish

ROOT = Path(__file__).resolve().parents[3]
RUNLOG = ROOT / "data" / "work" / "runlog.jsonl"
STATE = ROOT / "data" / "work" / "state"  # live state fetched by the publish (run log, hourly runs, registry)
STAGES = [("controller", "gateway", 5), ("gateway", "IoT hub", 20), ("IoT hub", "raw", 20),
          ("raw", "clean", 70), ("clean", "features", 70), ("features", "scores", 70), ("scores", "site", 1500)]


def _dump(o) -> bytes:
    return (json.dumps(o, separators=(",", ":"), ensure_ascii=False, default=str) + "\n").encode()


def _read_json(p: Path, default=None):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def _state(name: str):
    p = STATE / name
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() and p.stat().st_size else None
    except ValueError:
        return None


def _all_runs() -> list[dict]:
    """Earlier cycles from the prepared inputs plus the cloud run log, one entry per start."""
    rows = {}
    for f in (RUNLOG, STATE / "cloud_runlog.jsonl"):
        if f.exists():
            for line in f.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    r = json.loads(line)
                    rows[pd.Timestamp(r["start"])] = r
    return [rows[k] for k in sorted(rows)]


def runlog(now: pd.Timestamp, days: int = 30) -> list[dict]:
    """Runs of the last `days` days, starting no earlier than SFM_RUNS_FROM when it is set."""
    cut = now - pd.Timedelta(days=days)
    if os.environ.get("SFM_RUNS_FROM"):
        cut = max(cut, pd.Timestamp(os.environ["SFM_RUNS_FROM"]))
    return [r for r in _all_runs() if cut <= pd.Timestamp(r["start"]) <= now]


def hourly_stages(runs: list[dict], now: pd.Timestamp) -> dict:
    """Databricks stages timed from the latest successful hourly run: raw->clean from the last
    landing before it to the end of the pipeline task, then task to task, then to this publish."""
    def ok(r):
        res = {t["task_key"]: t.get("state", {}).get("result_state") for t in r.get("tasks", [])}
        return all(res.get(k) == "SUCCESS" for k in ("pipeline", "features", "score"))

    done = [r for r in (_state("hourly_runs.json") or []) if ok(r)]
    if not done:
        return {}
    t = {x["task_key"]: x for x in max(done, key=lambda r: r["start_time"])["tasks"]}

    def ms(v):
        return pd.Timestamp(v, unit="ms", tz="UTC")

    def mins(a, b):
        return round((b - a).total_seconds() / 60, 1)

    p0, p1, f1, s1 = (ms(t["pipeline"]["start_time"]), ms(t["pipeline"]["end_time"]),
                      ms(t["features"]["end_time"]), ms(t["score"]["end_time"]))
    out = {"clean->features": mins(p1, f1), "features->scores": mins(f1, s1)}
    landed = [pd.Timestamp(r["end"]) for r in runs if (r.get("consumer") or {}).get("landed")
              and p0 - pd.Timedelta(minutes=75) <= pd.Timestamp(r["end"]) <= p0]
    if landed:
        out["raw->clean"] = mins(max(landed), p1)
    if now > s1:
        out["scores->site"] = mins(s1, now)
    return out


def _registry() -> dict:
    """Current alias versions per registered model: {"maintenance_model": {"champion": 4, ...}}."""
    return {m: {a["alias_name"]: a["version_num"] for a in (_state(f"registry_{m}.json") or {}).get("aliases", [])}
            for m in ("maintenance_model", "inspection_model")}


def _alias(reg: dict, aliases: dict, model: str, alias: str):
    if reg.get(model, {}).get(alias) is not None:
        return reg[model][alias]
    h = aliases.get(model, {}).get(alias, [])
    return h[-1]["version"] if h else 1


def deployments(aliases: dict) -> dict:
    """dev from the prepared inputs; test and prod from the last successful delivery run and the
    prod registry aliases."""
    deps = _read_json(STATE / "deployments.json", {"environments": {}})
    out = {env: deps["environments"].get(env) for env in ("dev", "test", "prod")}
    for v in out.values():
        if v:
            v.pop("image", None)
    run = (_state("delivery.json") or [None])[0]
    if run:
        version = (ROOT / "pyproject.toml").read_text().split('version = "')[1].split('"')[0]
        prompts = (out.get("dev") or {}).get("prompts") or {"Assistant prompt": "v1", "Audit prompt": "v1"}
        base = {"bundle": f"{version}+{run['headSha'][:7]}", "at": run["updatedAt"]}
        reg = _registry()
        out["test"] = base | {"models": {}, "prompts": prompts}
        out["prod"] = base | {"models": {
            "Maintenance champion": f"v{_alias(reg, aliases, 'maintenance_model', 'champion')}",
            "Maintenance challenger": f"v{_alias(reg, aliases, 'maintenance_model', 'challenger')}",
            "Inspection": f"v{_alias(reg, aliases, 'inspection_model', 'champion')}"}, "prompts": prompts}
    out["rollback_drill"] = deps.get("rollback_drill")
    return out


def platform(now: pd.Timestamp, src: H.Sources, clock: ReplayClock) -> dict:
    runs = runlog(now)
    out = {}
    # pipelines and service levels
    last = runs[-1] if runs else None
    with_stages = [r for r in runs if r.get("stage_delays")]
    stage_delays = (with_stages[-1]["stage_delays"] if with_stages else {}) | hourly_stages(runs, now)
    out["pipelines"] = {
        "stages": [{"from": a, "to": b, "limit_minutes": lim,
                    "delay_minutes": stage_delays.get(f"{a}->{b}")} for a, b, lim in STAGES],
        "last_run": {k: last[k] for k in ("start", "end", "status", "kind")} if last else None,
        "runs_30d": len(runs)}
    hours = hourly_delay(runs)
    sched = [r for r in runs if r.get("scheduled")]
    batches = [b for r in runs for b in r.get("batches", [])]
    out["slos"] = [
        evaluate_slo(SLOS[0], sum(1 for v in hours.values() if v < 90), len(hours)),
        evaluate_slo(SLOS[1], sum(1 for r in sched if r["status"] == "succeeded"), len(sched)),
        evaluate_slo(SLOS[2], sum(1 for b in batches if b["ok"]), len(batches)),
    ]
    delays = sorted(hours.values())
    out["delivery_delay"] = {"hours": len(delays),
                             "p50": float(np.percentile(delays, 50)) if delays else None,
                             "p95": float(np.percentile(delays, 95)) if delays else None,
                             "histogram": np.histogram(delays, bins=[0, 15, 30, 45, 60, 90, 120, 240, 10_000])[0].tolist() if delays else None,
                             "bins": [0, 15, 30, 45, 60, 90, 120, 240]}
    # quality
    checks = {}
    for r in runs:
        for c in r.get("checks", []):
            k = (c["check"], c["layer"])
            e = checks.setdefault(k, {"check": c["check"], "layer": c["layer"], "last": None, "failures_7d": 0})
            e["last"] = c["result"]
            if pd.Timestamp(r["start"]) > now - pd.Timedelta(days=7) and c["result"] not in ("passed", "no data arrived"):
                e["failures_7d"] += 1
    out["quality"] = {"checks": list(checks.values()),
                      "quarantined_7d": sum(r.get("quarantined", 0) for r in runs
                                            if pd.Timestamp(r["start"]) > now - pd.Timedelta(days=7))}
    # models: champion and challenger, drift per feature in words
    feats = src.features("metropt3")
    pos = clock.position(now)
    recent = feats[(feats.index > pos.dataset_time - pd.Timedelta(days=7)) & (feats.index <= pos.dataset_time)]
    drift = []
    for f in ["tp3_mean_60", "res_mean_60", "dvp_mean_60", "oil_mean_60", "cur_mean_60", "loaded_share_60"]:
        v = psi(src.reference[f].to_numpy(), recent[f].to_numpy()) if len(recent) else float("nan")
        drift.append({"feature": f, "psi": None if v != v else round(v, 3), "level": drift_level(v)})
    test = _read_json(H.RESULTS / "test2020.json")
    aliases = _read_json(STATE / "aliases.json", {})
    reg = _registry()
    insp = {p: _read_json(I.RESULTS / f"{p}.json") for p in I.PRODUCTS}
    out["models"] = {
        "maintenance": {
            "champion": {"name": "Rules", "version": _alias(reg, aliases, "maintenance_model", "champion"), "warned": f"{test['approaches']['rules']['failures_warned']} of 3",
                         "false_alarms_per_week": round(test["approaches"]["rules"]["false_alarms_per_week"], 2)},
            "challenger": {"name": "Anomaly model", "version": _alias(reg, aliases, "maintenance_model", "challenger"), "warned": f"{test['approaches']['anomaly']['failures_warned']} of 3",
                           "false_alarms_per_week": round(test["approaches"]["anomaly"]["false_alarms_per_week"], 2)},
            "last_decision": (aliases.get("promotion_log") or [decide_promotion(
                test["approaches"]["rules"], test["approaches"]["anomaly"])])[-1]["reason"],
            "drift": drift},
        "inspection": {"in_use": {"name": "Patch-based detector", "version": _alias(reg, aliases, "inspection_model", "champion"),
                                  "image_auroc": {p: round(r["image_auroc"], 3) for p, r in insp.items()}},
                       "challenger": None},
    }
    # deployments
    out["deployments"] = deployments(aliases)
    # audit
    for name in ("this-platform", "sample-plant"):
        out[f"audit_{name}"] = _read_json(ROOT / "results" / "audit" / f"{name}.json")
    out["incidents"] = _read_json(ROOT / "results" / "incidents.json", [])
    return out


def usage(now: pd.Timestamp, files: dict) -> dict:
    """Free-tier use: IoT hub messages on the busiest day of the last 30 days, and the size of
    the published site data."""
    per_day: dict = {}
    for r in _all_runs():
        if now - pd.Timedelta(days=30) <= pd.Timestamp(r["start"]) <= now:
            d = r["start"][:10]
            per_day[d] = per_day.get(d, 0) + int((r.get("gateway") or {}).get("sent") or 0)
    out = {}
    if per_day:
        out["IoT hub messages, busiest day"] = {"used": f"{max(per_day.values()):,}", "limit": "8,000 per day"}
    size = sum(len(b) for b in files.values() if isinstance(b, bytes | bytearray))
    out["Published site data"] = {"used": f"{size / 1e6:.1f} MB", "limit": "1 GB (GitHub Pages)"}
    return out


def assistant_details() -> dict:
    ev = _read_json(ROOT / "results" / "agents" / "assistant_eval.json")
    return {"model": "openai/gpt-oss-120b on Groq",
            "prompt_version": os.environ.get("SFM_PROMPT_VERSION", "sfm_assistant_system v1"),
            "evaluation": ev["by_kind"] if ev else None,
            "limits": {"question_characters": 400, "tool_calls": 6, "seconds": 25,
                       "per_visitor_per_hour": 10, "per_day": 60},
            "privacy": "Questions are sent to the Groq service to be answered and are not stored by this site."}


def catalog() -> dict:
    items = []
    for name, desc in [
        ("bronze_telemetry", "Telemetry messages as received from the gateway, one row per minute message"),
        ("bronze_historian", "Compressor samples before go-live, migrated from the on-premises historian"),
        ("silver_telemetry", "Checked one-minute telemetry: typed, de-duplicated, gaps marked"),
        ("silver_historian_minutes", "Historian samples aggregated to one-minute rows"),
        ("gold_features", "Feature table shared by training and scoring: window features per minute"),
        ("gold_hourly_health", "Hourly coverage, delay from minute to arrival, compressor duty"),
        ("gold_daily_quality", "Daily received minutes, gaps and thin minutes"),
        ("scores_champion", "Champion health score per minute and alarms"),
        ("scores_challenger", "Challenger score per minute, logged in shadow, never alarming")]:
        items.append({"name": name, "description": desc})
    return {"items": items}


def build(out: Path, now: pd.Timestamp, go_live: pd.Timestamp) -> dict:
    clock = ReplayClock(go_live, H.DS_START, H.DS_END)
    src = H.Sources()
    files: dict[str, bytes] = {}
    counts: dict[str, int] = {}
    status, v7 = H.overview(src, now, clock)
    status["line"] = I.line_counts(now)
    files["overview/status.json"] = _dump(status)
    files["overview/health_7d.json"] = _dump(v7)
    counts["overview_points"] = len(v7["points"])
    for period in H.PERIODS:
        for name in H.APPROACHES:
            v = v7 if (period == "7d" and name == "rules") else H.period_view(src, period, name, now, clock)
            files[f"health/{period}_{name}.json"] = _dump(v)
        files[f"health/{period}_table.json"] = _dump(H.period_table(src, period, now, clock))
        files[f"health/{period}_signals.json"] = _dump(H.signals_view(src, period, now, clock))
    files["health/details.json"] = _dump(H.details())
    for p in I.PRODUCTS:
        files[f"inspection/{p}.json"] = _dump(I.product_view(p, files))
    plat = platform(now, src, clock)
    for k, v in plat.items():
        files[f"platform/{k}.json"] = _dump(v)
    files["assistant/details.json"] = _dump(assistant_details())
    try:
        from sfm.energy.build import build as energy_build

        en = energy_build(14, now.tz_convert("Europe/Oslo").date())
        for d in en["days"]:
            files[f"energy/{d['date']}.json"] = _dump(d)
        files["energy/index.json"] = _dump({"dates": [d["date"] for d in en["days"]], "area": en["area"],
                                            "attribution": en["attribution"],
                                            "forecast_evaluation": en["forecast_evaluation"],
                                            "power_cap_kwh_per_15min": en["power_cap_kwh_per_15min"]})
        if en["days"]:
            last = en["days"][-1]
            status["energy"] = {"date": last["date"], "saving_nok": last["plans"]["medium"]["saving_nok"],
                                "saving_share": last["plans"]["medium"]["saving_share"]}
            files["overview/status.json"] = _dump(status)
    except FileNotFoundError:
        pass  # steel dataset not downloaded: the Energy tab is not published
    # the assistant's view of the plant at this moment (the API reads it from the published site)
    import tempfile

    from sfm.agents import snapshot as AS

    as_of, cycle = AS.live_as_of(go_live, now)
    with tempfile.TemporaryDirectory() as d:
        AS.build(Path(d), go_live, as_of, cycle, frozen_snapshot=False)
        for p in sorted(Path(d).glob("*.json")):
            files[f"agent/{p.name}"] = p.read_bytes()
    files["catalog/index.json"] = _dump(catalog())
    files["platform/usage.json"] = _dump(usage(now, files))
    # inspection model for scoring uploads in the browser (loaded only on upload)
    import shutil

    mdir = out.parent / "models"
    mdir.mkdir(parents=True, exist_ok=True)
    for f in ["detector.onnx", "inspection_meta.json"] + [f"bank_{p}.bin" for p in I.PRODUCTS]:
        if (ROOT / "models" / f).exists():
            shutil.copy2(ROOT / "models" / f, mdir / f)
    snap = Snapshot(files=files, counts=counts, generated_replay_time=now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    return publish(snap, out)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--out", default=str(ROOT / "web" / "public" / "data"))
    p.add_argument("--now", default=None)
    p.add_argument("--go-live", default=os.environ.get("SFM_GO_LIVE", "2026-10-25T00:00:00Z"))
    p.add_argument("--runs-from", default=None, help="first run shown on the Platform tab")
    a = p.parse_args()
    if a.runs_from:
        os.environ["SFM_RUNS_FROM"] = a.runs_from
    now = pd.Timestamp(a.now) if a.now else pd.Timestamp.now(tz="UTC").floor("min")
    man = build(Path(a.out), now, pd.Timestamp(a.go_live))
    total = sum(m["bytes"] for m in man["files"].values())
    print(f"{len(man['files'])} files, {total:,} bytes")


if __name__ == "__main__":
    main()
