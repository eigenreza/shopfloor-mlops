"""Local scheduled cycle: the same steps the cloud runs, on this machine, every 15 minutes.

Each cycle: controller + gateway (send what became due since the checkpoint, over MQTT),
consumer (contract and Great Expectations, landing or quarantine), lakehouse (bronze, silver
with expectations), features and scoring (champion and challenger in shadow), then one line
in the run log with stage delays and check results. Hourly cycles also rebuild the site data.

Incidents can be injected for one cycle with --inject:
  gateway_offline   the gateway's link is down; the next cycle catches up from the outbox
  malformed         one malformed batch is sent; it must end in quarantine
  skip              the cycle is skipped (a late or missed scheduled run)

Run: python -m sfm.ops.local_cycle --loop 900
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import socket
import time
from pathlib import Path

import duckdb
import joblib
import pandas as pd

from sfm.cloud.consumer import MqttSource, run_once
from sfm.cloud.landing import LocalSink
from sfm.common.replay import ReplayClock
from sfm.edge.gateway import Gateway, GatewayConfig, MqttTransport, OpcUaReader
from sfm.features.sql import features_select
from sfm.lakehouse import local as lake
from sfm.lakehouse.pipeline_sql import EXPECTATIONS
from sfm.ml.alarms import AlarmRule, alarms_from_scores
from sfm.plant.plc import Plc, ReplaySource

ROOT = Path(__file__).resolve().parents[3]
LIVE = ROOT / "data" / "work" / "live"
RUNLOG = ROOT / "data" / "work" / "runlog.jsonl"
REPLAY = ROOT / "data" / "work" / "replay" / "metropt3_replay.parquet"
DS_START, DS_END = pd.Timestamp("2020-05-01"), pd.Timestamp("2020-09-01 04:00")


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class DownTransport:
    def send(self, body):
        raise ConnectionError("link down (injected)")

    def report(self, props):
        raise ConnectionError("link down (injected)")

    def close(self):
        pass


async def plant_and_gateway(go_live, host, port, inject) -> dict:
    t0 = time.time()
    clock = ReplayClock(go_live, DS_START, DS_END)
    url = f"opc.tcp://127.0.0.1:{_port()}/plc/"
    plc = Plc(ReplaySource.load(str(REPLAY), clock), url)
    await plc.setup()
    stop = asyncio.Event()
    task = asyncio.create_task(plc.run(stop, period_s=1.0))
    await asyncio.sleep(0.5)
    reader = OpcUaReader(url)
    await reader.connect()
    transport = DownTransport() if inject == "gateway_offline" else MqttTransport(host, port)
    cfg = GatewayConfig(opcua_url=url, state_dir=LIVE / "gateway", go_live=go_live, dataset_start=DS_START,
                        dataset_end=DS_END, max_catchup=pd.Timedelta(days=2))
    gw = Gateway(cfg, reader, transport)
    before = gw.outbox.last_minute()
    r = await gw.cycle()
    after = gw.outbox.last_minute()
    if after and after != before:
        # the first minute actually queued in this cycle (source gaps are not pipeline delay)
        import sqlite3

        with sqlite3.connect(str(LIVE / "gateway" / "gateway.sqlite")) as db:
            first = db.execute("SELECT MIN(minute) FROM outbox WHERE minute > ?", (before or "",)).fetchone()[0]
        r["oldest_new_minute"] = None if before is None else first
        r["newest_new_minute"] = after
    if inject == "malformed":
        bad = {"v": 1, "k": "agg", "dev": "apu-01", "seq": 999_999_999, "t": "2026-01-01T00:00:00Z",
               "dt": "2020-05-01T00:00:00", "cyc": 1, "n": 6, "a": {"oil": [500, 500, 500, 500]}, "d": {}}
        transport.send(json.dumps(bad).encode())
    await reader.close()
    transport.close()
    stop.set()
    await task
    r["seconds"] = round(time.time() - t0, 1)
    return r


def _newest_silver():
    db = LIVE / "lakehouse" / "lakehouse.duckdb"
    if not db.exists():
        return None
    try:
        with duckdb.connect(str(db), read_only=True) as con:
            v = con.execute("SELECT MAX(minute_utc) FROM silver_telemetry").fetchone()[0]
    except duckdb.Error:
        return None
    return pd.Timestamp(v).tz_localize("UTC") if v is not None else None


def silver_checks(con) -> list[dict]:
    out = []
    for name, cond, action in EXPECTATIONS:
        bad = con.execute(f"SELECT COUNT(*) FROM silver_telemetry WHERE NOT ({cond})").fetchone()[0]
        out.append({"check": name.replace("_", " "), "layer": "silver",
                    "result": "passed" if bad == 0 else f"{bad} rows {'dropped' if action else 'flagged'}"})
    return out


def score(con, frozen) -> dict:
    con.execute(f"CREATE OR REPLACE TABLE features AS {features_select('silver_telemetry', ts='minute_utc', extra_columns=('tp2_mean','tp3_mean','h1_mean','dvp_mean','res_mean','oil_mean','cur_mean'))}")
    f = con.execute("SELECT * FROM features ORDER BY minute_utc").df().set_index("minute_utc")
    out = {}
    for role, name in (("champion", "rules"), ("challenger", "anomaly")):
        m = joblib.load(ROOT / "data" / "work" / "models" / "maintenance" / f"{name}.joblib")
        s = pd.Series(m.score(f), index=f.index)
        a = alarms_from_scores(s, frozen["approaches"][name]["threshold"], AlarmRule())
        pd.DataFrame({"score": s}).to_parquet(LIVE / f"scores_{role}.parquet")
        a.to_parquet(LIVE / f"alarms_{role}.parquet")
        out[role] = {"minutes": len(s), "alarms": len(a), "last_minute": str(s.index.max())}
    return out


def cycle(go_live, host, port, inject: str | None, publish: bool) -> dict:
    start = pd.Timestamp.now(tz="UTC")
    entry = {"start": start.isoformat(), "kind": "15-minute cycle", "scheduled": True, "inject": inject}
    if inject == "skip":
        entry.update({"status": "skipped", "end": start.isoformat()})
        return entry
    try:
        LIVE.mkdir(parents=True, exist_ok=True)
        source = MqttSource(host, port, client_id="sfm-local-consumer")
        time.sleep(0.5)
        t_g = time.time()
        g = asyncio.run(plant_and_gateway(go_live, host, port, inject))
        t_c = time.time()
        c = run_once(source, LocalSink(LIVE / "volume"), idle_s=3.0)
        source.close()
        batches = [{"file": p.split("/")[-1], "ok": p.startswith("landing/")} for p in c["files"]]
        t_l = time.time()
        prev = _newest_silver()
        tables = lake.run(LIVE / "volume", LIVE / "lakehouse")
        con = duckdb.connect(str(LIVE / "lakehouse" / "lakehouse.duckdb"))
        checks = silver_checks(con)
        t_s = time.time()
        frozen = json.loads((ROOT / "results" / "maintenance" / "frozen.json").read_text())
        sc = score(con, frozen) if tables["silver_rows"] else {}
        newest = con.execute("SELECT MAX(minute_utc) FROM silver_telemetry").fetchone()[0]
        con.close()
        t_e = time.time()
        now = pd.Timestamp.now(tz="UTC")
        newest = pd.Timestamp(newest).tz_localize("UTC") if newest is not None else None
        arrived = newest is not None and (prev is None or newest > prev)
        landing = "passed" if all(b["ok"] for b in batches) else "batch quarantined"
        if not batches:
            landing = "no data arrived"
        entry.update({
            "status": "succeeded", "end": now.isoformat(), "gateway": g,
            "consumer": {k: v for k, v in c.items() if k != "files"}, "batches": batches,
            "quarantined": c["quarantined"], "tables": tables, "scores": sc,
            # delivery delay: end of this cycle minus the oldest minute it delivered (none if nothing
            # arrived); freshness: end of this cycle minus the newest scored minute
            "delay_minutes": (round((now - prev - pd.Timedelta(minutes=1)).total_seconds() / 60, 1)
                              if arrived and prev is not None else None),
            "freshness_minutes": round((now - newest).total_seconds() / 60, 1) if newest is not None else None,
            "newest_silver_minute": newest.isoformat() if newest is not None else None,
            "stage_delays": None if not arrived else {"controller->gateway": round((t_c - t_g) / 60, 1),
                             "gateway->IoT hub": round((t_c - t_g) / 60, 1),
                             "IoT hub->raw": round((t_l - t_c) / 60, 1),
                             "raw->clean": round((t_s - t_l) / 60, 1),
                             "clean->features": round((t_e - t_s) / 120, 1),
                             "features->scores": round((t_e - t_s) / 120, 1)},
            "checks": [{"check": "contract", "layer": "landing", "result": landing},
                       {"check": "plausible ranges (Great Expectations)", "layer": "landing", "result": landing}] + checks,
        })
        if publish:
            from sfm.ops.publish_site import build

            build(ROOT / "web" / "public" / "data", now.floor("min"), go_live)
    except Exception as e:  # recorded, never hidden
        entry.update({"status": "failed", "end": pd.Timestamp.now(tz="UTC").isoformat(),
                      "error": f"{type(e).__name__}: {str(e)[:200]}"})
    return entry


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--go-live", default=os.environ.get("SFM_GO_LIVE", "2026-10-25T00:00:00Z"))
    p.add_argument("--mqtt-host", default="localhost")
    p.add_argument("--mqtt-port", type=int, default=18830)
    p.add_argument("--loop", type=float, default=0)
    p.add_argument("--inject", default=None, help="name, or name@N to inject in cycle N")
    p.add_argument("--cycles", type=int, default=0, help="stop after N cycles (0 = no limit)")
    a = p.parse_args()
    go_live = pd.Timestamp(a.go_live)
    inject_at = {}
    for item in (a.inject.split(",") if a.inject else []):
        name, _, n = item.partition("@")
        inject_at[int(n or 1)] = name
    i = 0
    while True:
        i += 1
        e = cycle(go_live, a.mqtt_host, a.mqtt_port, inject_at.get(i), publish=(i % 4 == 1))
        RUNLOG.parent.mkdir(parents=True, exist_ok=True)
        with RUNLOG.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(e, default=str) + "\n")
        print(json.dumps({k: e.get(k) for k in ("start", "status", "inject", "delay_minutes", "freshness_minutes", "quarantined")}), flush=True)
        if not a.loop or (a.cycles and i >= a.cycles):
            break
        time.sleep(max(0.0, a.loop - (pd.Timestamp.now(tz="UTC") - pd.Timestamp(e["start"])).total_seconds()))


if __name__ == "__main__":
    main()
