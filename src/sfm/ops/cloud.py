"""Small operations used by the scheduled workflows.

  python -m sfm.ops.cloud ensure-replay                 build the replay file if missing
  python -m sfm.ops.cloud device-cert --hub H --out D   short-lived device certificate
  python -m sfm.ops.cloud gateway                       burst: controller + gateway, state in the volume
  python -m sfm.ops.cloud inspection                    score a replay batch of inspection images
  python -m sfm.ops.cloud alert --source S --run R --step T
  python -m sfm.ops.cloud fetch-published --url U --out D
  python -m sfm.ops.cloud fixture-load --volume V
  python -m sfm.ops.cloud api-package --out D
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
UCI_ZIP = "https://archive.ics.uci.edu/static/public/791/metropt+3+dataset.zip"
REPLAY = ROOT / "data" / "work" / "replay" / "metropt3_replay.parquet"
DEVICE = "apu-01"
RUN = ROOT / "data" / "work" / "run"  # this run's step results, for the run record


def ensure_replay() -> None:
    if REPLAY.exists():
        print("replay file present")
        return
    from sfm.plant.prepare_replay import prepare

    raw = ROOT / "data" / "raw" / "metropt3"
    raw.mkdir(parents=True, exist_ok=True)
    z = raw / "metropt3.zip"
    if not z.exists():
        urllib.request.urlretrieve(UCI_ZIP, z)
    with zipfile.ZipFile(z) as zf:
        name = next(n for n in zf.namelist() if n.endswith(".csv"))
        zf.extract(name, raw / "extracted")
    print(prepare(raw / "extracted" / name, REPLAY))


def device_cert(hub: str, out: Path) -> str:
    """Creates a self-signed certificate valid for one hour and registers its thumbprint on the
    device identity through Entra ID (az login with the automation identity). The private key
    stays in the runner and is deleted at the end of the run."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, DEVICE)])
    now = dt.datetime.now(dt.UTC)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(minutes=5))
            .not_valid_after(now + dt.timedelta(hours=1)).sign(key, hashes.SHA256()))
    out.mkdir(parents=True, exist_ok=True)
    (out / "key.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                    serialization.NoEncryption()))
    (out / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    thumb = cert.fingerprint(hashes.SHA256()).hex().upper()
    hub_name = hub.split(".")[0]
    base = ["az", "iot", "hub", "device-identity"]
    exists = subprocess.run(base + ["show", "-n", hub_name, "-d", DEVICE, "--auth-type", "login"],
                            capture_output=True).returncode == 0
    if exists:
        cmd = base + ["update", "-n", hub_name, "-d", DEVICE, "--auth-type", "login",
                      "--primary-thumbprint", thumb, "--secondary-thumbprint", thumb]
    else:
        cmd = base + ["create", "-n", hub_name, "-d", DEVICE, "--auth-type", "login", "--am", "x509_thumbprint",
                      "--ptp", thumb, "--stp", thumb]
    subprocess.run(cmd, check=True, capture_output=True)
    return thumb


def _sink():
    from sfm.cloud.volume import VolumeSink

    return VolumeSink.from_env()


def gateway_burst() -> dict:
    """Controller and gateway for everything due since the checkpoint; the gateway's outbox and
    budget live in the volume between runs."""
    import asyncio

    import pandas as pd

    from sfm.common.replay import ReplayClock
    from sfm.edge.gateway import Gateway, GatewayConfig, IoTHubTransport, OpcUaReader
    from sfm.plant.plc import Plc, ReplaySource

    sink = _sink()
    state = ROOT / "data" / "work" / "gateway"
    state.mkdir(parents=True, exist_ok=True)
    for f in ("gateway.sqlite", "budget.json"):
        data = sink.read(f"_checkpoints/{f}")
        if data:
            (state / f).write_bytes(data)
    go_live = pd.Timestamp(os.environ["SFM_GO_LIVE"])
    ds0, ds1 = pd.Timestamp("2020-05-01"), pd.Timestamp("2020-09-01 04:00")

    async def run():
        clock = ReplayClock(go_live, ds0, ds1)
        url = "opc.tcp://127.0.0.1:4840/plc/"
        plc = Plc(ReplaySource.load(str(REPLAY), clock), url)
        await plc.setup()
        stop = asyncio.Event()
        task = asyncio.create_task(plc.run(stop))
        await asyncio.sleep(1)
        reader = OpcUaReader(url)
        await reader.connect()
        transport = IoTHubTransport(os.environ["SFM_IOTHUB_HOST"], DEVICE, os.environ["SFM_DEVICE_CERT"],
                                    os.environ["SFM_DEVICE_KEY"])
        cfg = GatewayConfig(opcua_url=url, state_dir=state, go_live=go_live, dataset_start=ds0, dataset_end=ds1)
        gw = Gateway(cfg, reader, transport)
        before = gw.outbox.last_minute()
        r = await gw.cycle()
        after = gw.outbox.last_minute()
        if after and after != before and before is not None:
            # the first minute queued in this run (source gaps are not pipeline delay)
            import sqlite3

            with sqlite3.connect(str(state / "gateway.sqlite")) as db:
                r["oldest_new_minute"] = db.execute("SELECT MIN(minute) FROM outbox WHERE minute > ?",
                                                    (before,)).fetchone()[0]
            r["newest_new_minute"] = after
        await reader.close()
        transport.close()
        stop.set()
        await task
        return r

    import time

    t0 = time.time()
    r = asyncio.run(run())
    for f in ("gateway.sqlite", "budget.json"):
        if (state / f).exists():
            sink.write(f"_checkpoints/{f}", (state / f).read_bytes())
    RUN.mkdir(parents=True, exist_ok=True)  # read by the run record
    (RUN / "gateway.json").write_text(json.dumps(r | {"start": t0, "end": time.time()}, default=str))
    print(json.dumps(r, default=str))
    return r


def record_run(status: str, scheduled: bool, start: str) -> dict:
    """Appends this replay run to the run log in the volume (read by the daily publish):
    status, what the gateway sent, what landed or went to quarantine, and how long the plant-side
    stages took. The Databricks stages are timed from the hourly run by the publish."""
    sink = _sink()
    now = dt.datetime.now(dt.UTC)
    g = json.loads((RUN / "gateway.json").read_text()) if (RUN / "gateway.json").exists() else None
    c = json.loads((RUN / "consumer.json").read_text()) if (RUN / "consumer.json").exists() else None
    arrived = bool(c and c["received"])
    oldest = g.get("oldest_new_minute") if g else None
    entry = {"start": start, "end": now.isoformat(), "kind": "15-minute cycle", "scheduled": scheduled,
             "status": "succeeded" if status == "success" else "failed",
             "gateway": {k: v for k, v in (g or {}).items() if k not in ("start", "end")} or None,
             "consumer": {k: c[k] for k in ("received", "landed", "quarantined")} if c else None,
             "batches": [{"file": p.rsplit("/", 1)[-1], "ok": "quarantine" not in p} for p in (c or {}).get("files", [])],
             "quarantined": c["quarantined"] if c else 0,
             # delivery delay: end of this run minus the oldest minute it delivered
             "delay_minutes": (round((now - dt.datetime.fromisoformat(oldest.replace("Z", "+00:00"))
                                      ).total_seconds() / 60 - 1, 1) if arrived and oldest else None),
             "freshness_minutes": None,
             # newest minute landed in this run (read by the data-delay objective)
             "newest_silver_minute": g.get("newest_new_minute") if arrived and g else None,
             "stage_delays": None if not (arrived and g) else {
                 "controller->gateway": round((g["end"] - g["start"]) / 60, 1),
                 "gateway->IoT hub": round((g["end"] - g["start"]) / 60, 1),
                 "IoT hub->raw": round(max(0.0, c["end"] - g["end"]) / 60, 1)},
             "checks": [] if not c else [
                 {"check": "contract", "layer": "landing",
                  "result": "no data arrived" if not arrived else ("passed" if not c["quarantined"] else "failed")},
                 {"check": "plausible ranges (Great Expectations)", "layer": "landing",
                  "result": "no data arrived" if not arrived else ("passed" if not c["quarantined"] else "failed")}]}
    log = (sink.read("runs/runlog.jsonl") or b"").decode()
    cut = now - dt.timedelta(days=60)
    keep = [line for line in log.splitlines()
            if line.strip() and dt.datetime.fromisoformat(json.loads(line)["start"]) > cut]
    sink.write("runs/runlog.jsonl", ("\n".join(keep + [json.dumps(entry)]) + "\n").encode())
    print(json.dumps({k: entry[k] for k in ("start", "status", "delay_minutes", "quarantined")}))
    return entry


def inspection_batch(n: int = 15) -> dict:
    """Scores n images of the published gallery, cycled, and appends today's counts."""
    from sfm.api.inspection import Inspector

    site = "https://eigenreza.github.io/shopfloor-mlops/data/"
    models = ROOT / "models"
    if not (models / "detector.onnx").exists():  # the published site carries the model files
        models.mkdir(parents=True, exist_ok=True)
        for f in ["detector.onnx", "inspection_meta.json"] + [f"bank_{p}.bin" for p in ("pcb1", "capsules", "cashew")]:
            (models / f).write_bytes(urllib.request.urlopen(site.replace("/data/", "/models/") + f).read())
    ins = Inspector(models)
    sink = _sink()
    day = dt.datetime.now(dt.UTC).strftime("%Y-%m-%d")
    path = f"inspection/replay/{day}.json"
    counts = json.loads(sink.read(path) or b'{"checked": 0, "rejected": 0, "next": 0}')
    items = []
    for p in ("pcb1", "capsules", "cashew"):
        items += [(p, it["image"]) for it in json.loads(urllib.request.urlopen(site + f"inspection/{p}.json").read())["gallery"]]
    for k in range(n):
        p, img = items[(counts["next"] + k) % len(items)]
        r = ins.score(p, urllib.request.urlopen(site + img).read())
        counts["checked"] += 1
        counts["rejected"] += r["verdict"] == "defect"
    counts["next"] = (counts["next"] + n) % len(items)
    sink.write(path, json.dumps(counts).encode())
    print(json.dumps(counts))
    return counts


def alert(source: str, run: str, step: str) -> None:
    sink = _sink()
    doc = json.loads(sink.read("alerts/alerts.json") or b'{"alerts": []}')
    now = dt.datetime.now(dt.UTC)
    doc["alerts"] = [a for a in doc["alerts"]
                     if dt.datetime.fromisoformat(a["at"]) > now - dt.timedelta(days=60)]
    doc["alerts"].append({"at": now.isoformat(), "source": source, "run": run, "step": step,
                          "runbook": "docs/runbook.md#pipeline-run-failed"})
    sink.write("alerts/alerts.json", json.dumps(doc, indent=1).encode())


def fetch_published(url: str, out: Path) -> int:
    """Downloads the previously published data and verifies it against its manifest. Refuses
    (exit 1) if the manifest exists but any file is missing or changed."""
    out.mkdir(parents=True, exist_ok=True)
    try:
        man_bytes = urllib.request.urlopen(url + "manifest.json", timeout=30).read()
    except Exception:
        print("no previous publication found; starting fresh")
        return 0
    man = json.loads(man_bytes)
    for name, meta in man["files"].items():
        data = urllib.request.urlopen(url + name, timeout=30).read()
        if hashlib.sha256(data).hexdigest() != meta["sha256"]:
            print(f"previous state does not match its manifest: {name}")
            return 1
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        (out / name).write_bytes(data)
    (out / "manifest.json").write_bytes(man_bytes)
    print(f"previous state verified: {len(man['files'])} files")
    return 0


def fixture_load(volume: str) -> None:
    """Lands the six-hour fixture as telemetry batches in the test volume."""
    import pandas as pd

    from sfm.cloud.landing import land_batch
    from sfm.cloud.volume import VolumeSink
    from sfm.edge.core import aggregate_minute
    from sfm.ml.offline import load_metropt3

    sink = VolumeSink(os.environ["DATABRICKS_HOST"], os.environ["DATABRICKS_TOKEN"], volume)
    raw = load_metropt3(ROOT / "tests" / "fixtures" / "metropt3_sample.csv")
    raw["minute"] = raw["timestamp"].dt.floor("min")
    msgs, prev = [], None
    # the six hours end just before now, so delays and freshness look like a live plant's
    go = pd.Timestamp.now(tz="UTC").floor("h") - pd.Timedelta(hours=7)
    for i, (m, g) in enumerate(raw.groupby("minute"), 1):
        rows = [dict(r, ts=r["timestamp"]) for r in g.to_dict("records")]
        msg = aggregate_minute(rows, go + (m - raw["minute"].min()), m, 1, previous=prev)
        msg["seq"] = i
        prev = {k: rows[-1][k] for k in rows[-1] if k not in ("timestamp", "ts", "minute")}
        msgs.append(msg)
    for k in range(0, len(msgs), 120):
        print(land_batch(msgs[k:k + 120], sink))
    # one hour of history before go-live, landed as the historian migration lands it
    import io

    start = raw["timestamp"].min()
    hist = raw[raw["timestamp"] < start + pd.Timedelta(hours=1)].copy()
    hist["ts"] = (go - pd.Timedelta(hours=1)) + (hist["timestamp"] - start)
    signals = [c for c in raw.columns if c not in ("timestamp", "minute")]
    buf = io.BytesIO()
    hist[["ts", *signals]].astype({c: "float64" for c in signals}).to_parquet(buf, index=False)
    day = (go - pd.Timedelta(hours=1)).date()
    sink.write(f"landing/historian/date={day}/part-fixture.parquet", buf.getvalue())
    print([{"area": "landing", "path": f"landing/historian/date={day}/part-fixture.parquet", "rows": len(hist)}])


SITE_INPUTS = ["data/work/scores", "data/work/features", "data/work/minutes", "data/work/models/maintenance",
               "data/work/models/inspection", "models", "data/raw/steel/extracted/Steel_industry_data.csv",
               "data/cache/prices", "data/work/runlog.jsonl", "data/work/state/aliases.json",
               "data/work/state/deployments.json"]


def pack_site_inputs(out: Path) -> dict:
    """The prepared files the site is built from (scores, features, trained models, the gallery's
    source images), packed once and kept in the prod artifacts volume for the daily publish."""
    import numpy as np

    from sfm.ops import site_inspection as I

    files = []
    for rel in SITE_INPUTS:
        p = ROOT / rel
        files += [q for q in sorted(p.rglob("*")) if q.is_file()] if p.is_dir() else ([p] if p.exists() else [])
    for product in I.PRODUCTS:  # only the images the gallery draws, chosen exactly as the gallery does
        d = np.load(I.WORK / f"test_{product}.npz", allow_pickle=False)
        rng = np.random.default_rng(I.SEED)
        good = rng.choice(np.where(d["labels"] == 0)[0], 6, replace=False)
        bad = rng.choice(np.where(d["labels"] == 1)[0], 6, replace=False)
        files += [I.VISA / str(d["images"][i]) for i in np.concatenate([good, bad])]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(f, f.relative_to(ROOT).as_posix())
    return {"files": len(files), "bytes": out.stat().st_size}


def reset_schema(schema: str, catalog: str = "workspace") -> list[str]:
    """Drops every table and view in a schema (the test environment between runs), so a newly
    deployed pipeline can create its tables again."""
    import httpx

    host = os.environ["DATABRICKS_HOST"].rstrip("/")
    head = {"Authorization": f"Bearer {os.environ['DATABRICKS_TOKEN']}"}
    r = httpx.get(f"{host}/api/2.1/unity-catalog/tables", headers=head, timeout=60,
                  params={"catalog_name": catalog, "schema_name": schema})
    r.raise_for_status()
    kind = {"MATERIALIZED_VIEW": "MATERIALIZED VIEW", "VIEW": "VIEW"}
    dropped = []
    for t in r.json().get("tables", []):
        sql = f"DROP {kind.get(t.get('table_type'), 'TABLE')} IF EXISTS {t['full_name']}"
        q = httpx.post(f"{host}/api/2.0/sql/statements", headers=head, timeout=120,
                       json={"warehouse_id": os.environ["SFM_WAREHOUSE_ID"], "statement": sql, "wait_timeout": "50s"})
        q.raise_for_status()
        state = q.json()["status"]["state"]
        if state != "SUCCEEDED":
            raise RuntimeError(f"{sql}: {state} {q.json()['status'].get('error', {}).get('message', '')}")
        dropped.append(t["full_name"])
    return dropped


def api_package(out: Path) -> None:
    """Code, prompts, docs and models for the web app (built on deploy from requirements.txt)."""
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for d in ("src", "prompts", "docs", "contracts", "reference"):
        shutil.copytree(ROOT / d, out / d, ignore=shutil.ignore_patterns("__pycache__"))
    for f in ("pyproject.toml", "README.md", "LICENSE"):
        shutil.copy2(ROOT / f, out / f)
    shutil.copytree(ROOT / "examples" / "sample-plant", out / "examples" / "sample-plant")
    (out / "results" / "audit").mkdir(parents=True)  # the audit's accepted list, with reasons
    shutil.copy2(ROOT / "results" / "audit" / "accepted.json", out / "results" / "audit" / "accepted.json")
    models = ROOT / "models"
    if not (models / "detector.onnx").exists():  # not in the repository: take the registered champion's files
        import mlflow

        got = Path(mlflow.artifacts.download_artifacts(
            f"models:/{os.environ.get('SFM_MODEL_PREFIX', '')}inspection_model@champion",
            dst_path=str(out / "models_download")))
        models = got / "artifacts" / "models"
    shutil.copytree(models, out / "models")
    shutil.rmtree(out / "models_download", ignore_errors=True)
    (out / "requirements.txt").write_text(".[api]\n" + (ROOT / "requirements" / "agents.txt").read_text())


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ensure-replay")
    d = sub.add_parser("device-cert")
    d.add_argument("--hub", required=True)
    d.add_argument("--out", default=".device")
    sub.add_parser("gateway")
    i = sub.add_parser("inspection")
    i.add_argument("-n", type=int, default=15)
    a = sub.add_parser("alert")
    a.add_argument("--source", required=True)
    a.add_argument("--run", required=True)
    a.add_argument("--step", required=True)
    f = sub.add_parser("fetch-published")
    f.add_argument("--url", required=True)
    f.add_argument("--out", required=True)
    x = sub.add_parser("fixture-load")
    x.add_argument("--volume", required=True)
    ps = sub.add_parser("pack-site-inputs")
    ps.add_argument("--out", default="site-inputs.zip")
    rs = sub.add_parser("reset-schema")
    rs.add_argument("--schema", required=True)
    k = sub.add_parser("api-package")
    k.add_argument("--out", default="api-package")
    rr = sub.add_parser("record-run")
    rr.add_argument("--status", required=True, help="the workflow status: success, failure, cancelled")
    rr.add_argument("--scheduled", action="store_true")
    rr.add_argument("--start", required=True)
    args = p.parse_args()
    if args.cmd == "ensure-replay":
        ensure_replay()
    elif args.cmd == "device-cert":
        device_cert(args.hub, Path(args.out))
        print("device certificate registered")
    elif args.cmd == "gateway":
        gateway_burst()
    elif args.cmd == "inspection":
        inspection_batch(args.n)
    elif args.cmd == "alert":
        alert(args.source, args.run, args.step)
    elif args.cmd == "fetch-published":
        sys.exit(fetch_published(args.url, Path(args.out)))
    elif args.cmd == "fixture-load":
        fixture_load(args.volume)
    elif args.cmd == "pack-site-inputs":
        print(json.dumps(pack_site_inputs(Path(args.out))))
    elif args.cmd == "reset-schema":
        print(json.dumps({"dropped": reset_schema(args.schema)}))
    elif args.cmd == "api-package":
        api_package(Path(args.out))
    elif args.cmd == "record-run":
        record_run(args.status, args.scheduled, args.start)


if __name__ == "__main__":
    main()
