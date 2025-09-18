"""Controller to gateway over real OPC UA, with an in-memory transport.

Covers: history-based catch-up, minute aggregation from real fixture rows, store-and-forward
across an outage without loss, and the daily budget limit.
"""

import asyncio
from pathlib import Path

import pandas as pd
import pytest

from sfm.common.replay import ReplayClock
from sfm.edge.gateway import Gateway, GatewayConfig, OpcUaReader
from sfm.plant.plc import Plc, ReplaySource

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "metropt3_sample.csv"
DS_START = pd.Timestamp("2020-03-01 06:00")
DS_END = pd.Timestamp("2020-03-01 12:00")
GO_LIVE = pd.Timestamp("2026-12-01 00:00", tz="UTC")


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


class MemoryTransport:
    def __init__(self):
        self.bodies: list[bytes] = []
        self.up = True
        self.reports = []

    def send(self, body):
        if not self.up:
            raise ConnectionError("offline")
        self.bodies.append(body)

    def report(self, props):
        self.reports.append(props)

    def close(self):
        pass


@pytest.fixture
async def plant(tmp_path, unused_tcp_port):
    clock = Clock(GO_LIVE + pd.Timedelta(minutes=30))
    rc = ReplayClock(GO_LIVE, DS_START, DS_END)
    src = ReplaySource.load(str(FIXTURE), rc)
    url = f"opc.tcp://127.0.0.1:{unused_tcp_port}/plc/"
    plc = Plc(src, url, now=clock)
    await plc.setup()
    stop = asyncio.Event()
    task = asyncio.create_task(plc.run(stop, period_s=0.05))
    await asyncio.sleep(0.5)
    reader = OpcUaReader(url)
    await reader.connect()
    transport = MemoryTransport()
    cfg = GatewayConfig(opcua_url=url, state_dir=tmp_path / "gw", go_live=GO_LIVE,
                        dataset_start=DS_START, dataset_end=DS_END, daily_blocks=7000)
    gw = Gateway(cfg, reader, transport, now=clock)
    yield clock, gw, transport, src
    await reader.close()
    stop.set()
    await task


@pytest.fixture
def unused_tcp_port():
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _minutes(bodies):
    import json

    return [json.loads(b)["t"] for b in bodies]


@pytest.mark.integration
async def test_catch_up_from_go_live_sends_one_message_per_closed_minute(plant):
    clock, gw, transport, src = plant
    r = await gw.cycle()
    assert r["sent"] == 30
    mins = _minutes(transport.bodies)
    assert mins[0] == "2026-12-01T00:00:00Z" and mins[-1] == "2026-12-01T00:29:00Z"
    assert len(set(mins)) == 30


@pytest.mark.integration
async def test_aggregate_matches_raw_fixture_rows(plant):
    import json

    clock, gw, transport, src = plant
    await gw.cycle()
    first = json.loads(transport.bodies[0])
    raw = pd.read_csv(FIXTURE, parse_dates=["timestamp"])
    minute = raw[(raw.timestamp >= DS_START) & (raw.timestamp < DS_START + pd.Timedelta(minutes=1))]
    assert first["n"] == len(minute)
    assert first["a"]["tp3"][0] == pytest.approx(minute["TP3"].mean(), abs=1e-3)
    assert first["a"]["oil"][2] == pytest.approx(minute["Oil_temperature"].max(), abs=1e-3)
    assert first["dt"] == "2020-03-01T06:00:00"


@pytest.mark.integration
async def test_outage_is_buffered_and_caught_up_without_loss(plant):
    clock, gw, transport, src = plant
    await gw.cycle()
    transport.up = False
    clock.t += pd.Timedelta(minutes=40)
    r = await gw.cycle()
    assert r["sent"] == 0 and r["depth"] == 40
    transport.up = True
    clock.t += pd.Timedelta(minutes=5)
    r = await gw.cycle()
    assert r["sent"] == 45 and r["depth"] == 0
    mins = _minutes(transport.bodies)
    assert len(mins) == len(set(mins)) == 75
    assert mins == sorted(mins)


@pytest.mark.integration
async def test_budget_stops_sending_and_keeps_the_rest_queued(plant):
    from sfm.edge.core import blocks, encode

    clock, gw, transport, src = plant
    await gw.collect()
    per_msg = blocks(encode(gw.outbox.peek(1)[0][1]))
    gw.budget.daily_blocks = 10 * per_msg
    r = gw.flush()
    assert r["sent"] == 10
    assert r["refused"] == 1
    assert r["depth"] == 20
    assert gw.budget.shortfall(clock()) == per_msg
