"""One pass through the whole thin path on fixture data.

controller (OPC UA) -> gateway -> MQTT broker -> consumer -> landing files -> bronze ->
silver -> health score -> published snapshot for the site.

The controller runs on a simulated clock so a few hours of fixture data replay in seconds.

Run: python -m sfm.skeleton --mqtt-port 1883 --out web/public/data
"""

from __future__ import annotations

import argparse
import asyncio
import json
import socket
import tempfile
from pathlib import Path

import pandas as pd

from sfm.cloud.consumer import MqttSource, run_once
from sfm.cloud.landing import LocalSink
from sfm.common.replay import ReplayClock
from sfm.edge.gateway import Gateway, GatewayConfig, MqttTransport, OpcUaReader
from sfm.lakehouse import local as lake
from sfm.ml import placeholder
from sfm.plant.plc import Plc, ReplaySource
from sfm.publish.snapshot import build_snapshot, publish

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "metropt3_sample.csv"
DS_START = pd.Timestamp("2020-03-01 06:00")
DS_END = pd.Timestamp("2020-03-01 12:00")


class FixedClock:
    def __init__(self, t: pd.Timestamp):
        self.t = t

    def __call__(self) -> pd.Timestamp:
        return self.t


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def run(work: Path, out: Path, mqtt_host: str, mqtt_port: int,
              go_live: pd.Timestamp, hours: float = 6.0) -> dict:
    clock = FixedClock(go_live + pd.Timedelta(hours=hours))
    rc = ReplayClock(go_live, DS_START, DS_END)
    url = f"opc.tcp://127.0.0.1:{_free_port()}/plc/"
    plc = Plc(ReplaySource.load(str(FIXTURE), rc), url, now=clock)
    await plc.setup()
    stop = asyncio.Event()
    plc_task = asyncio.create_task(plc.run(stop, period_s=0.2))
    await asyncio.sleep(0.5)

    consumer_id = f"sfm-consumer-{work.name}"
    source = MqttSource(mqtt_host, mqtt_port, client_id=consumer_id)
    await asyncio.sleep(0.5)

    reader = OpcUaReader(url)
    await reader.connect()
    transport = MqttTransport(mqtt_host, mqtt_port)
    cfg = GatewayConfig(opcua_url=url, state_dir=work / "gateway", go_live=go_live,
                        dataset_start=DS_START, dataset_end=DS_END,
                        max_catchup=pd.Timedelta(hours=hours + 1))
    gw = Gateway(cfg, reader, transport, now=clock)
    gw_result = await gw.cycle()
    await reader.close()
    transport.close()
    stop.set()
    await plc_task

    volume = work / "volume"
    consumed = run_once(source, LocalSink(volume), idle_s=2.0)
    source.close()

    tables = lake.run(volume, work / "lakehouse")
    silver = pd.read_parquet(work / "lakehouse" / "tables" / "silver_telemetry" / "part-0.parquet")
    scores = placeholder.score(silver)
    threshold = float(scores["score"].quantile(0.999)) + 1.0
    man = publish(build_snapshot(silver, scores, threshold, now=clock()), out)
    return {"gateway": gw_result, "consumer": {k: v for k, v in consumed.items() if k != "files"},
            "lakehouse": tables, "published": sorted(man["files"])}


def main() -> None:
    p = argparse.ArgumentParser(description="Walking skeleton on fixture data")
    p.add_argument("--mqtt-host", default="localhost")
    p.add_argument("--mqtt-port", type=int, default=1883)
    p.add_argument("--out", default=str(ROOT / "web" / "public" / "data"))
    p.add_argument("--work", default=None)
    p.add_argument("--go-live", default=None, help="UTC instant; default: 6 hours ago")
    a = p.parse_args()
    go_live = pd.Timestamp(a.go_live) if a.go_live else \
        (pd.Timestamp.now(tz="UTC").floor("min") - pd.Timedelta(hours=6))
    work = Path(a.work) if a.work else Path(tempfile.mkdtemp(prefix="sfm-skeleton-"))
    r = asyncio.run(run(work, Path(a.out), a.mqtt_host, a.mqtt_port, go_live))
    print(json.dumps(r, indent=1, default=str))


if __name__ == "__main__":
    main()
