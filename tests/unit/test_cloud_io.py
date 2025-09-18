"""Volume sink (Files API, mocked) and Event Hubs checkpoint store."""

import json

import httpx
import pytest

from sfm.cloud.eventhub import VolumeCheckpointStore
from sfm.cloud.landing import LocalSink
from sfm.cloud.volume import VolumeSink


def _sink_with(handler):
    s = VolumeSink("https://example.cloud.databricks.com", "tok", "/Volumes/shopfloor/sfm_dev/raw")
    s.client = httpx.Client(transport=httpx.MockTransport(handler),
                            headers={"Authorization": "Bearer tok"})
    return s


def test_volume_write_puts_to_files_api_with_overwrite():
    seen = {}

    def handler(req: httpx.Request):
        seen["method"], seen["url"], seen["body"] = req.method, str(req.url), req.content
        seen["auth"] = req.headers["Authorization"]
        return httpx.Response(204)

    _sink_with(handler).write("landing/telemetry/date=2026-12-01/a b.json", b"{}\n")
    assert seen["method"] == "PUT"
    assert seen["url"] == ("https://example.cloud.databricks.com/api/2.0/fs/files/Volumes/shopfloor/"
                           "sfm_dev/raw/landing/telemetry/date%3D2026-12-01/a%20b.json?overwrite=true")
    assert seen["body"] == b"{}\n"
    assert seen["auth"] == "Bearer tok"


def test_volume_read_missing_returns_none_and_errors_do_not_leak_token():
    assert _sink_with(lambda r: httpx.Response(404)).read("x") is None
    with pytest.raises(IOError) as e:
        _sink_with(lambda r: httpx.Response(500)).write("x", b"")
    assert "tok" not in str(e.value)


def test_volume_path_must_be_a_volume():
    with pytest.raises(ValueError):
        VolumeSink("https://h", "t", "/tmp/x")


def test_checkpoints_move_only_on_commit(tmp_path):
    sink = LocalSink(tmp_path)
    store = VolumeCheckpointStore(sink)
    store.update_checkpoint({"partition_id": "0", "offset": "100", "sequence_number": 7})
    assert store.list_checkpoints("ns", "hub", "cg") == []
    assert sink.read("_checkpoints/eventhub.json") is None
    store.commit()
    again = VolumeCheckpointStore(sink)
    cps = again.list_checkpoints("ns", "hub", "cg")
    assert cps == [{"partition_id": "0", "offset": "100", "sequence_number": 7}]
    assert json.loads(sink.read("_checkpoints/eventhub.json"))["checkpoints"]["0"]["offset"] == "100"
