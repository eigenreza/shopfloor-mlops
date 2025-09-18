"""OPC UA server that plays the compressor's controller.

Every MetroPT-3 signal is an OPC UA variable under Objects/CompressedAirUnit. The server
replays the recording on today's clock (see sfm.common.replay): current values follow the
replay, and an on-board history answers OPC UA HistoryRead requests for any past interval
up to the present, the way a controller with a local historian does. Each value carries its
replay time as the OPC UA source timestamp.

Run: python -m sfm.plant.plc --data replay.parquet --go-live 2026-12-01T00:00:00Z
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd
from asyncua import Server, ua
from asyncua.server.history import HistoryStorageInterface

from sfm.common.replay import ReplayClock
from sfm.common.signals import ALL_SIGNALS, ANALOG

log = logging.getLogger("plc")

NAMESPACE = "urn:shopfloor-mlops:compressed-air-unit"
OBJECT_NAME = "CompressedAirUnit"
MAX_VALUES_PER_READ = 10_000


def _to_utc(ts: Any) -> pd.Timestamp:
    t = pd.Timestamp(ts)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


class ReplaySource:
    """The recording as arrays, plus the replay clock that maps it onto today."""

    def __init__(self, frame: pd.DataFrame, clock: ReplayClock):
        frame = frame.sort_values("timestamp")
        self.times = frame["timestamp"].to_numpy(dtype="datetime64[ns]")
        self.values = frame[ALL_SIGNALS].to_numpy(dtype=np.float64)
        self.clock = clock

    @classmethod
    def load(cls, path: str, clock: ReplayClock) -> ReplaySource:
        if path.endswith(".parquet"):
            df = pd.read_parquet(path)
        else:
            df = pd.read_csv(path)
        df = df.drop(columns=[c for c in df.columns if c.startswith("Unnamed")])
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        return cls(df, clock)

    def rows_between(self, start: pd.Timestamp, end: pd.Timestamp, limit: int | None = None
                     ) -> tuple[list[pd.Timestamp], np.ndarray]:
        """Rows whose replay time lies in [start, end], in time order."""
        out_t: list[pd.Timestamp] = []
        out_v: list[np.ndarray] = []
        start, end = _to_utc(start), _to_utc(end)
        if end < self.clock.go_live:
            return [], np.empty((0, len(ALL_SIGNALS)))
        start = max(start, self.clock.go_live)
        for cycle, ds0, ds1 in self.clock.dataset_windows(start, end + pd.Timedelta(microseconds=1)):
            i0 = np.searchsorted(self.times, np.datetime64(ds0.to_datetime64()), "left")
            i1 = np.searchsorted(self.times, np.datetime64(ds1.to_datetime64()), "left")
            for i in range(i0, i1):
                out_t.append(self.clock.replay_time(pd.Timestamp(self.times[i]), cycle))
                out_v.append(self.values[i])
                if limit is not None and len(out_t) >= limit:
                    return out_t, np.vstack(out_v)
        return out_t, (np.vstack(out_v) if out_v else np.empty((0, len(ALL_SIGNALS))))

    def latest(self, now: pd.Timestamp) -> tuple[pd.Timestamp, np.ndarray] | None:
        t, v = self.rows_between(now - pd.Timedelta(minutes=10), now)
        return (t[-1], v[-1]) if t else None


class ReplayHistory(HistoryStorageInterface):
    """Answers HistoryRead for the signal variables straight from the recording."""

    def __init__(self, source: ReplaySource, now: Callable[[], pd.Timestamp]):
        super().__init__(MAX_VALUES_PER_READ)
        self.source = source
        self.now = now
        self.columns: dict[ua.NodeId, int] = {}

    async def init(self) -> None:
        return None

    async def new_historized_node(self, node_id, period, count=0) -> None:
        return None

    async def save_node_value(self, node_id, datavalue) -> None:
        return None

    async def read_node_history(self, node_id, start, end, nb_values):
        col = self.columns.get(node_id)
        if col is None:
            return [], None
        now = self.now()
        start = _to_utc(start) if start not in (None, ua.get_win_epoch()) else self.source.clock.go_live
        end = _to_utc(end) if end not in (None, ua.get_win_epoch()) else now
        end = min(end, now)
        limit = min(nb_values or MAX_VALUES_PER_READ, MAX_VALUES_PER_READ)
        times, vals = self.source.rows_between(start, end, limit=limit + 1)
        cont = None
        if len(times) > limit:
            cont = times[limit].to_pydatetime()
            times, vals = times[:limit], vals[:limit]
        dvs = []
        for t, row in zip(times, vals):
            ts = t.to_pydatetime()
            dvs.append(ua.DataValue(ua.Variant(float(row[col]), ua.VariantType.Double),
                                    SourceTimestamp=ts, ServerTimestamp=ts))
        return dvs, cont

    async def new_historized_event(self, *a, **k):
        return None

    async def save_event(self, event):
        return None

    async def read_event_history(self, *a, **k):
        return [], None

    async def stop(self) -> None:
        return None


class Plc:
    def __init__(self, source: ReplaySource, endpoint: str = "opc.tcp://0.0.0.0:4840/plc/",
                 now: Callable[[], pd.Timestamp] | None = None):
        self.source = source
        self.endpoint = endpoint
        self.now = now or (lambda: pd.Timestamp.now(tz="UTC"))
        self.server = Server()
        self.nodes: dict[str, Any] = {}
        self.status: dict[str, Any] = {}

    async def setup(self) -> None:
        await self.server.init()
        self.server.set_endpoint(self.endpoint)
        self.server.set_server_name("Compressed-air unit controller (replay)")
        self.server.set_security_policy([ua.SecurityPolicyType.NoSecurity])
        idx = await self.server.register_namespace(NAMESPACE)
        obj = await self.server.nodes.objects.add_object(idx, OBJECT_NAME)
        history = ReplayHistory(self.source, self.now)
        self.server.iserver.history_manager.set_storage(history)
        for col, name in enumerate(ALL_SIGNALS):
            var = await obj.add_variable(idx, name, 0.0, varianttype=ua.VariantType.Double)
            await var.write_attribute(ua.AttributeIds.Historizing,
                                      ua.DataValue(ua.Variant(True, ua.VariantType.Boolean)))
            await var.set_attr_bit(ua.AttributeIds.AccessLevel, ua.AccessLevel.HistoryRead)
            await var.set_attr_bit(ua.AttributeIds.UserAccessLevel, ua.AccessLevel.HistoryRead)
            if name in ANALOG:
                await var.add_property(idx, "EngineeringUnits", ANALOG[name])
            history.columns[var.nodeid] = col
            self.nodes[name] = var
        self.status["dataset_time"] = await obj.add_variable(idx, "DatasetTime", "")
        self.status["cycle"] = await obj.add_variable(idx, "ReplayCycle", 0,
                                                      varianttype=ua.VariantType.Int32)

    async def tick(self) -> None:
        now = self.now()
        if now < self.source.clock.go_live:
            return
        latest = self.source.latest(now)
        pos = self.source.clock.position(now)
        await self.status["dataset_time"].write_value(pos.dataset_time.isoformat())
        await self.status["cycle"].write_value(ua.Variant(pos.cycle, ua.VariantType.Int32))
        if latest is None:
            return
        t, row = latest
        ts = t.to_pydatetime()
        for col, name in enumerate(ALL_SIGNALS):
            await self.server.write_attribute_value(
                self.nodes[name].nodeid,
                ua.DataValue(ua.Variant(float(row[col]), ua.VariantType.Double),
                             SourceTimestamp=ts, ServerTimestamp=ts))

    async def run(self, stop: asyncio.Event | None = None, period_s: float = 1.0) -> None:
        async with self.server:
            log.info("controller listening on %s", self.endpoint)
            while stop is None or not stop.is_set():
                await self.tick()
                await asyncio.sleep(period_s)


def simulated_clock(start: pd.Timestamp, speed: float) -> Callable[[], pd.Timestamp]:
    """A clock that starts at `start` and runs `speed` times faster than real time."""
    t0 = time.monotonic()
    return lambda: start + pd.Timedelta(seconds=(time.monotonic() - t0) * speed)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--data", required=True)
    p.add_argument("--go-live", required=True, help="UTC instant mapped to 1 May 2020")
    p.add_argument("--dataset-start", default="2020-05-01 00:00:00")
    p.add_argument("--dataset-end", default=None)
    p.add_argument("--endpoint", default="opc.tcp://0.0.0.0:4840/plc/")
    p.add_argument("--sim-start", default=None, help="start a simulated clock at this UTC time")
    p.add_argument("--speed", type=float, default=1.0)
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("asyncua").setLevel(logging.WARNING)

    df = pd.read_parquet(a.data) if a.data.endswith(".parquet") else pd.read_csv(a.data)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    ds_start = pd.Timestamp(a.dataset_start)
    ds_end = pd.Timestamp(a.dataset_end) if a.dataset_end else df["timestamp"].max().ceil("h")
    clock = ReplayClock(_to_utc(a.go_live), ds_start, ds_end)
    now = simulated_clock(_to_utc(a.sim_start), a.speed) if a.sim_start else None
    plc = Plc(ReplaySource(df, clock), a.endpoint, now)
    asyncio.run(_serve(plc))


async def _serve(plc: Plc) -> None:
    await plc.setup()
    await plc.run()


if __name__ == "__main__":
    main()
