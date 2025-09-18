"""Edge gateway: reads the controller over OPC UA and forwards one-minute aggregates.

Flow per cycle:
1. Read every signal's history from the controller since the last closed minute
   (OPC UA HistoryRead), so a reconnect after an outage catches up without loss.
2. Aggregate each closed minute into one telemetry message and put it in the outbox
   (SQLite, store-and-forward).
3. Send queued messages oldest first while the transport is up and the daily budget allows.
   A failed send leaves the message queued for the next cycle.

Transports: MQTT to a local broker (dev and test) or Azure IoT Hub over MQTT (prod). Both
publish the same bytes to the same topic layout.

Run once (scheduled bursts): python -m sfm.edge.gateway --once
Run continuously:            python -m sfm.edge.gateway
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import pandas as pd

from sfm.common.replay import ReplayClock
from sfm.common.signals import ALL_SIGNALS, DIGITAL
from sfm.edge.core import (
    DEVICE_ID,
    Budget,
    Outbox,
    aggregate_minute,
    blocks,
    encode,
    minutes_closed,
)

log = logging.getLogger("gateway")

TOPIC = "devices/{device}/messages/events/"


class Transport(Protocol):
    def send(self, body: bytes) -> None: ...
    def report(self, props: dict) -> None: ...
    def close(self) -> None: ...


class MqttTransport:
    """Publishes to a local MQTT broker with QoS 1 and waits for the broker's acknowledgement."""

    def __init__(self, host: str, port: int = 1883, device: str = DEVICE_ID, timeout: float = 10):
        import paho.mqtt.client as mqtt

        self.device = device
        self.timeout = timeout
        self.client = mqtt.Client(client_id=f"gw-{device}", clean_session=True)
        self.client.connect(host, port, keepalive=30)
        self.client.loop_start()

    def send(self, body: bytes) -> None:
        info = self.client.publish(TOPIC.format(device=self.device), body, qos=1)
        info.wait_for_publish(timeout=self.timeout)
        if not info.is_published():
            raise ConnectionError("broker did not acknowledge")

    def report(self, props: dict) -> None:
        self.client.publish(f"$sfm/{self.device}/twin/reported", json.dumps(props), qos=1)

    def close(self) -> None:
        self.client.loop_stop()
        self.client.disconnect()


class IoTHubTransport:
    """Azure IoT Hub device client over MQTT, authenticated with an X.509 certificate."""

    def __init__(self, hostname: str, device: str, cert_file: str, key_file: str):
        from azure.iot.device import X509, IoTHubDeviceClient

        x509 = X509(cert_file=cert_file, key_file=key_file)
        self.client = IoTHubDeviceClient.create_from_x509_certificate(
            x509=x509, hostname=hostname, device_id=device)
        self.client.connect()

    def send(self, body: bytes) -> None:
        from azure.iot.device import Message

        m = Message(body, content_encoding="utf-8", content_type="application/json")
        self.client.send_message(m)

    def report(self, props: dict) -> None:
        self.client.patch_twin_reported_properties(props)

    def close(self) -> None:
        self.client.shutdown()


class OpcUaReader:
    def __init__(self, url: str):
        self.url = url
        self.client = None
        self.nodes: dict[str, object] = {}

    async def connect(self) -> None:
        from asyncua import Client

        from sfm.plant.plc import NAMESPACE, OBJECT_NAME

        self.client = Client(self.url, timeout=10)
        await self.client.connect()
        idx = await self.client.get_namespace_index(NAMESPACE)
        obj = await self.client.nodes.objects.get_child(f"{idx}:{OBJECT_NAME}")
        for name in ALL_SIGNALS:
            self.nodes[name] = await obj.get_child(f"{idx}:{name}")

    async def close(self) -> None:
        if self.client is not None:
            await self.client.disconnect()
            self.client = None

    async def read_range(self, start: pd.Timestamp, end: pd.Timestamp) -> list[dict]:
        """All samples with source time in [start, end], merged across signals."""
        rows: dict[pd.Timestamp, dict] = {}
        s, e = start.to_pydatetime(), end.to_pydatetime()
        for name, node in self.nodes.items():
            for dv in await node.read_raw_history(s, e, numvalues=0):
                ts = pd.Timestamp(dv.SourceTimestamp)
                ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
                rows.setdefault(ts, {"ts": ts})[name] = float(dv.Value.Value)
        return [rows[t] for t in sorted(rows)]


@dataclass
class GatewayConfig:
    opcua_url: str
    state_dir: Path
    go_live: pd.Timestamp
    dataset_start: pd.Timestamp
    dataset_end: pd.Timestamp
    daily_blocks: int = 7000
    max_catchup: pd.Timedelta = pd.Timedelta(days=2)
    read_chunk: pd.Timedelta = pd.Timedelta(hours=1)
    device: str = DEVICE_ID
    version: str = "0.1.0"


class Gateway:
    def __init__(self, cfg: GatewayConfig, reader: OpcUaReader, transport: Transport | None,
                 now=None):
        self.cfg = cfg
        self.reader = reader
        self.transport = transport
        self.now = now or (lambda: pd.Timestamp.now(tz="UTC"))
        cfg.state_dir.mkdir(parents=True, exist_ok=True)
        self.outbox = Outbox(cfg.state_dir / "gateway.sqlite")
        self.budget = Budget(cfg.state_dir / "budget.json", cfg.daily_blocks)
        self.clock = ReplayClock(cfg.go_live, cfg.dataset_start, cfg.dataset_end)
        self.offline = False

    # -- reading and aggregation --

    def _checkpoint(self) -> pd.Timestamp:
        v = self.outbox.get_meta("closed_until")
        if v:
            return pd.Timestamp(v)
        return max(self.cfg.go_live, self.now().floor("min") - self.cfg.max_catchup)

    async def collect(self) -> int:
        """Read new samples, aggregate closed minutes into the outbox. Returns minutes queued."""
        start = self._checkpoint()
        now = self.now()
        watermark = now.floor("min")
        if watermark <= start:
            return 0
        if watermark - start > self.cfg.max_catchup:
            log.warning("gap of %s exceeds catch-up limit, skipping to %s", watermark - start,
                        watermark - self.cfg.max_catchup)
            start = watermark - self.cfg.max_catchup
        prev = json.loads(self.outbox.get_meta("previous_digital") or "{}")
        queued = 0
        cur = start
        while cur < watermark:
            nxt = min(cur + self.cfg.read_chunk, watermark)
            samples = await self.reader.read_range(cur, nxt - pd.Timedelta(microseconds=1))
            for minute, rows in minutes_closed(samples, watermark=nxt).items():
                pos = self.clock.position(minute)
                msg = aggregate_minute(rows, minute, pos.dataset_time.floor("min"), pos.cycle,
                                       previous=prev, device=self.cfg.device)
                if self.outbox.put(msg["t"], msg):
                    queued += 1
                last = rows[-1]
                prev = {k: last[k] for k in DIGITAL if k in last}
            self.outbox.set_meta("closed_until", nxt.isoformat())
            self.outbox.set_meta("previous_digital", json.dumps(prev))
            cur = nxt
        return queued

    # -- sending --

    def flush(self, max_messages: int = 100_000) -> dict:
        sent = refused = 0
        link_ok = True
        if self.transport is None or self.offline:
            return {"sent": 0, "refused": 0, "depth": self.outbox.depth(), "offline": True}
        while sent < max_messages:
            batch = self.outbox.peek(200)
            if not batch:
                break
            acked = []
            stop = False
            for seq, msg in batch:
                body = encode(msg)
                n = blocks(body)
                if not self.budget.try_spend(n, self.now()):
                    refused += 1
                    stop = True
                    break
                try:
                    self.transport.send(body)
                except Exception as exc:  # network errors keep the message queued
                    log.warning("send failed, keeping %d queued: %s", self.outbox.depth(), exc)
                    link_ok = False
                    stop = True
                    break
                acked.append(seq)
                sent += 1
            self.outbox.ack(acked)
            if stop:
                break
        self.outbox.prune_sent()
        return {"sent": sent, "refused": refused, "depth": self.outbox.depth(), "offline": not link_ok}

    def report_twin(self, result: dict) -> None:
        if self.transport is None or self.offline:
            return
        props = {"gateway": {"version": self.cfg.version, "buffer_depth": result["depth"],
                             "last_send": self.now().isoformat(),
                             "budget_used_blocks": self.budget.used(self.now()),
                             "budget_refused_blocks": self.budget.shortfall(self.now())}}
        try:
            self.transport.report(props)
        except Exception as exc:
            log.warning("twin report failed: %s", exc)

    async def cycle(self) -> dict:
        queued = await self.collect()
        result = self.flush()
        result["queued"] = queued
        self.report_twin(result)
        return result


def _transport_from_env() -> Transport | None:
    kind = os.environ.get("SFM_TRANSPORT", "mqtt")
    if kind == "mqtt":
        return MqttTransport(os.environ.get("SFM_MQTT_HOST", "localhost"),
                             int(os.environ.get("SFM_MQTT_PORT", "1883")))
    if kind == "iothub":
        return IoTHubTransport(os.environ["SFM_IOTHUB_HOST"], os.environ.get("SFM_DEVICE", DEVICE_ID),
                               os.environ["SFM_DEVICE_CERT"], os.environ["SFM_DEVICE_KEY"])
    if kind == "none":
        return None
    raise ValueError(f"unknown transport {kind}")


async def _main_async(a) -> None:
    cfg = GatewayConfig(
        opcua_url=a.opcua,
        state_dir=Path(a.state_dir),
        go_live=pd.Timestamp(a.go_live).tz_convert("UTC") if pd.Timestamp(a.go_live).tzinfo
        else pd.Timestamp(a.go_live).tz_localize("UTC"),
        dataset_start=pd.Timestamp(a.dataset_start),
        dataset_end=pd.Timestamp(a.dataset_end),
        daily_blocks=a.daily_blocks,
    )
    reader = OpcUaReader(cfg.opcua_url)
    for _attempt in range(30):
        try:
            await reader.connect()
            break
        except Exception as exc:
            log.info("waiting for controller (%s)", exc)
            await asyncio.sleep(2)
    else:
        raise SystemExit("controller not reachable")
    transport = None
    for _attempt in range(30):
        try:
            transport = _transport_from_env()
            break
        except Exception as exc:
            log.info("waiting for transport (%s)", exc)
            await asyncio.sleep(2)
    gw = Gateway(cfg, reader, transport)
    if a.resend_from:
        log.info("queued %d messages again from %s", gw.outbox.resend_from(a.resend_from), a.resend_from)
    try:
        while True:
            r = await gw.cycle()
            log.info("cycle: %s", r)
            if a.once:
                break
            await asyncio.sleep(a.period)
    finally:
        await reader.close()
        if transport is not None:
            transport.close()


def main() -> None:
    p = argparse.ArgumentParser(description="Edge gateway")
    p.add_argument("--opcua", default=os.environ.get("SFM_OPCUA_URL", "opc.tcp://localhost:4840/plc/"))
    p.add_argument("--state-dir", default=os.environ.get("SFM_GATEWAY_STATE", "data/work/gateway"))
    p.add_argument("--go-live", default=os.environ.get("SFM_GO_LIVE"))
    p.add_argument("--dataset-start", default="2020-05-01 00:00:00")
    p.add_argument("--dataset-end", default=os.environ.get("SFM_DATASET_END", "2020-09-01 04:00:00"))
    p.add_argument("--daily-blocks", type=int, default=int(os.environ.get("SFM_DAILY_BLOCKS", "7000")))
    p.add_argument("--period", type=float, default=30.0)
    p.add_argument("--once", action="store_true")
    p.add_argument("--resend-from", default=None,
                   help="queue messages from this minute (YYYY-MM-DDTHH:MM:00Z) again, then run")
    a = p.parse_args()
    if not a.go_live:
        raise SystemExit("--go-live or SFM_GO_LIVE is required")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("asyncua").setLevel(logging.WARNING)
    asyncio.run(_main_async(a))


if __name__ == "__main__":
    main()
