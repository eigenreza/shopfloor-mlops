"""Reads telemetry from the IoT hub's built-in Event Hubs-compatible endpoint.

Uses the Event Hubs SDK with a consumer group. Checkpoints (one offset per partition) are kept
in a small JSON file in the same volume the data lands in, so no storage account is needed.
A checkpoint moves only after the batch it covers has been written, so a crash repeats a
batch rather than losing it; the silver layer removes the duplicate.

The connection string is the hub's listen-only policy, read from SFM_EVENTHUB_CONNECTION.
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any

from azure.eventhub import CheckpointStore, EventHubConsumerClient

log = logging.getLogger("eventhub")

CHECKPOINT_PATH = "_checkpoints/eventhub.json"


class VolumeCheckpointStore(CheckpointStore):
    """Checkpoints and ownership kept as one JSON document in the sink."""

    def __init__(self, sink, path: str = CHECKPOINT_PATH):
        self.sink = sink
        self.path = path
        raw = sink.read(path)
        self.doc: dict[str, Any] = json.loads(raw) if raw else {"checkpoints": {}, "ownership": {}}
        self.pending: dict[str, dict] = {}

    def list_ownership(self, fully_qualified_namespace, eventhub_name, consumer_group, **kw):
        return list(self.doc["ownership"].values())

    def claim_ownership(self, ownership_list, **kw):
        now = time.time()
        claimed = []
        for o in ownership_list:
            o = dict(o)
            o["last_modified_time"] = now
            o["etag"] = str(now)
            self.doc["ownership"][o["partition_id"]] = o
            claimed.append(o)
        return claimed

    def update_checkpoint(self, checkpoint, **kw):
        # held back until commit(), after the data has been written
        self.pending[checkpoint["partition_id"]] = dict(checkpoint)

    def list_checkpoints(self, fully_qualified_namespace, eventhub_name, consumer_group, **kw):
        return list(self.doc["checkpoints"].values())

    def commit(self) -> None:
        if not self.pending:
            return
        self.doc["checkpoints"].update(self.pending)
        self.pending = {}
        self.sink.write(self.path, json.dumps(self.doc, indent=1).encode("utf-8"))


class EventHubSource:
    def __init__(self, connection: str, sink, consumer_group: str = "sfm-consumer"):
        self.store = VolumeCheckpointStore(sink)
        self.client = EventHubConsumerClient.from_connection_string(
            connection, consumer_group=consumer_group, checkpoint_store=self.store)

    @classmethod
    def from_env(cls, sink) -> EventHubSource:
        return cls(os.environ["SFM_EVENTHUB_CONNECTION"], sink,
                   os.environ.get("SFM_CONSUMER_GROUP", "sfm-consumer"))

    def drain(self, idle_s: float = 3.0, max_s: float = 300.0) -> list[dict]:
        out: list[dict] = []
        last = {"t": time.monotonic()}
        t0 = time.monotonic()

        def on_batch(ctx, events):
            for e in events:
                try:
                    out.append(json.loads(e.body_as_str(encoding="UTF-8")))
                except ValueError:
                    out.append({"_unparseable": e.body_as_str(encoding="UTF-8")[:2000]})
            if events:
                last["t"] = time.monotonic()
                ctx.update_checkpoint(events[-1])

        import threading

        stop = threading.Event()

        def watchdog():
            while not stop.is_set():
                if time.monotonic() - last["t"] > idle_s or time.monotonic() - t0 > max_s:
                    self.client.close()
                    return
                time.sleep(0.2)

        w = threading.Thread(target=watchdog, daemon=True)
        w.start()
        try:
            self.client.receive_batch(on_event_batch=on_batch, max_batch_size=300,
                                      max_wait_time=idle_s, starting_position="-1")
        finally:
            stop.set()
        log.info("received %d events", len(out))
        return out

    def commit(self) -> None:
        self.store.commit()

    def close(self) -> None:
        try:
            self.client.close()
        except Exception:
            pass
