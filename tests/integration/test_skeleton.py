"""The whole thin path on fixtures, against a real MQTT broker.

Needs a broker: `docker compose up -d mqtt` (or set SFM_TEST_MQTT_PORT). Skipped otherwise.
"""

import asyncio
import json
import os
import socket

import pandas as pd
import pytest

from sfm import skeleton

HOST = os.environ.get("SFM_TEST_MQTT_HOST", "localhost")
PORT = int(os.environ.get("SFM_TEST_MQTT_PORT", "18830"))


def _broker_up() -> bool:
    try:
        with socket.create_connection((HOST, PORT), timeout=1):
            return True
    except OSError:
        return False


@pytest.mark.integration
@pytest.mark.skipif(not _broker_up(), reason="no MQTT broker")
def test_thin_path_end_to_end(tmp_path):
    go_live = pd.Timestamp("2026-12-01 00:00", tz="UTC")
    out = tmp_path / "site"
    r = asyncio.run(skeleton.run(tmp_path / "work", out, HOST, PORT, go_live, hours=2.0))
    assert r["gateway"]["sent"] == 120
    assert r["consumer"]["received"] == 120
    assert r["consumer"]["landed"] == 120
    assert r["lakehouse"] == {"bronze_rows": 120, "silver_rows": 120}

    man = json.loads((out / "manifest.json").read_text())
    assert set(man["files"]) == {"overview/status.json", "overview/health_7d.json"}
    status = json.loads((out / "overview" / "status.json").read_text())
    assert status["last_data_utc"] == "2026-12-01T01:59:00Z"
    assert status["last_dataset_minute"] == "2020-03-01 07:59:00"
    health = json.loads((out / "overview" / "health_7d.json").read_text())
    assert len(health["points"]) == 12  # 2 hours in 10-minute steps

    silver = pd.read_parquet(tmp_path / "work" / "lakehouse" / "tables" / "silver_telemetry"
                             / "part-0.parquet")
    assert silver["minute_utc"].is_unique
    assert (silver["gap_minutes"] == 0).all()
