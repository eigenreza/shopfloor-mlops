"""Telemetry consumer: reads gateway messages and lands checked batches as files.

Sources:
- MQTT (dev and test): a persistent session on the local broker, so messages published
  while the consumer is away are delivered on the next run.
- Event Hubs (prod): the IoT hub's built-in Event Hubs-compatible endpoint, read with a
  consumer group; per-partition checkpoints are stored as a small JSON file next to the data.

Each run drains what is available, groups messages into batches per UTC day, runs the
landing checks and writes each batch to landing or quarantine.

Run: python -m sfm.cloud.consumer --source mqtt --sink-dir data/work/volume
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import queue
import time
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

from sfm.cloud.landing import LocalSink, Sink, land_batch

log = logging.getLogger("consumer")

BATCH_MAX = 500


class MqttSource:
    def __init__(self, host: str, port: int = 1883, client_id: str = "sfm-consumer",
                 topic: str = "devices/+/messages/events/"):
        import paho.mqtt.client as mqtt

        self.q: queue.Queue = queue.Queue()
        self.client = mqtt.Client(client_id=client_id, clean_session=False)
        self.client.on_message = lambda c, u, m: self.q.put(m.payload)
        self.client.on_connect = lambda c, u, f, rc: c.subscribe(topic, qos=1)
        self.client.connect(host, port, keepalive=30)
        self.client.loop_start()

    def drain(self, idle_s: float = 3.0, max_s: float = 300.0) -> list[dict]:
        out, bad = [], 0
        t0 = time.monotonic()
        while time.monotonic() - t0 < max_s:
            try:
                payload = self.q.get(timeout=idle_s)
            except queue.Empty:
                break
            try:
                out.append(json.loads(payload))
            except ValueError:
                bad += 1
                out.append({"_unparseable": payload.decode("utf-8", "replace")[:2000]})
        if bad:
            log.warning("%d messages were not valid JSON", bad)
        return out

    def commit(self) -> None:
        """MQTT acknowledges on receipt; nothing to commit."""

    def close(self) -> None:
        self.client.loop_stop()
        self.client.disconnect()


def batches(messages: Iterable[dict]) -> list[list[dict]]:
    by_day: dict[str, list[dict]] = defaultdict(list)
    for m in messages:
        by_day[str(m.get("t", "unknown"))[:10]].append(m)
    out = []
    for day in sorted(by_day):
        msgs = sorted(by_day[day], key=lambda m: (str(m.get("t", "")), m.get("seq", 0)))
        for i in range(0, len(msgs), BATCH_MAX):
            out.append(msgs[i:i + BATCH_MAX])
    return out


def run_once(source, sink: Sink, idle_s: float = 3.0) -> dict:
    msgs = source.drain(idle_s=idle_s)
    landed = quarantined = 0
    paths = []
    for b in batches(msgs):
        for f in land_batch(b, sink):
            paths.append(f["path"])
            if f["area"] == "landing":
                landed += f["messages"]
            else:
                quarantined += f["messages"]
    source.commit()
    return {"received": len(msgs), "landed": landed, "quarantined": quarantined, "files": paths}


def main() -> None:
    p = argparse.ArgumentParser(description="Telemetry consumer")
    p.add_argument("--source", choices=["mqtt", "eventhub"], default="mqtt")
    p.add_argument("--sink-dir", default=os.environ.get("SFM_SINK_DIR", "data/work/volume"))
    p.add_argument("--sink", choices=["local", "volume"], default=os.environ.get("SFM_SINK", "local"))
    p.add_argument("--idle", type=float, default=3.0)
    p.add_argument("--loop", type=float, default=0.0, help="repeat every N seconds (0 = once)")
    p.add_argument("--report", default=None, help="write the last run's counts to this JSON file")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")

    if a.sink == "local":
        sink: Sink = LocalSink(a.sink_dir)
    else:
        from sfm.cloud.volume import VolumeSink

        sink = VolumeSink.from_env()

    if a.source == "mqtt":
        src = MqttSource(os.environ.get("SFM_MQTT_HOST", "localhost"),
                         int(os.environ.get("SFM_MQTT_PORT", "1883")))
    else:
        from sfm.cloud.eventhub import EventHubSource

        src = EventHubSource.from_env(sink)
    try:
        while True:
            r = run_once(src, sink, a.idle)
            log.info("run: received=%s landed=%s quarantined=%s", r["received"], r["landed"],
                     r["quarantined"])
            if a.report:  # read by the run record (sfm.ops.cloud record-run)
                Path(a.report).parent.mkdir(parents=True, exist_ok=True)
                Path(a.report).write_text(json.dumps(r | {"end": time.time()}))
            if a.loop <= 0:
                break
            time.sleep(a.loop)
    finally:
        src.close()


if __name__ == "__main__":
    main()
