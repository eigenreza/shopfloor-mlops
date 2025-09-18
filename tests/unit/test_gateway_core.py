"""Gateway core: 1-minute aggregation, message size, daily budget, store-and-forward."""

import json

import pandas as pd
import pytest

from sfm.common.signals import ALL_SIGNALS, ANALOG, DIGITAL
from sfm.edge.core import (
    BLOCK_BYTES,
    Budget,
    Outbox,
    aggregate_minute,
    blocks,
    encode,
    minutes_closed,
)

T = pd.Timestamp("2026-12-01 10:00", tz="UTC")


def sample(ts, **over):
    row = {s: 0.0 for s in ALL_SIGNALS}
    row.update({"TP2": 9.0, "TP3": 9.2, "H1": 9.1, "DV_pressure": 0.0, "Reservoirs": 9.2,
                "Oil_temperature": 60.0, "Motor_current": 4.0})
    row.update(over)
    row["ts"] = ts
    return row


def six_samples(minute=T, worst=False):
    rows = []
    for i in range(6):
        ts = minute + pd.Timedelta(seconds=10 * i)
        over = {"TP2": 8.0 + i * 0.5, "COMP": float(i % 2)}
        if worst:
            over = {s: 12345.678901 + i for s in ANALOG} | {s: float(i % 2) for s in DIGITAL}
        rows.append(sample(ts, **over))
    return rows


def test_aggregate_mean_min_max_last_and_digital_share_and_transitions():
    agg = aggregate_minute(six_samples(), minute=T, dataset_minute=pd.Timestamp("2020-05-01 10:00"),
                           cycle=1)
    tp2 = agg["a"]["tp2"]
    assert tp2 == [pytest.approx(9.25), 8.0, 10.5, 10.5]
    comp = agg["d"]["comp"]
    assert comp == [pytest.approx(0.5), 5]
    assert agg["n"] == 6
    assert agg["t"] == "2026-12-01T10:00:00Z"
    assert agg["dt"] == "2020-05-01T10:00:00"


def test_previous_value_counts_a_transition_at_minute_boundary():
    agg = aggregate_minute(six_samples(), minute=T, dataset_minute=pd.Timestamp("2020-05-01 10:00"),
                           cycle=1, previous={"COMP": 1.0})
    assert agg["d"]["comp"][1] == 6


def test_message_fits_two_blocks_even_with_wide_values():
    agg = aggregate_minute(six_samples(worst=True), minute=T,
                           dataset_minute=pd.Timestamp("2020-05-01 10:00"), cycle=12)
    agg["seq"] = 10**9
    body = encode(agg)
    assert len(body) <= 2 * BLOCK_BYTES
    assert json.loads(body)["seq"] == 10**9


def test_blocks_rounds_up_to_half_kilobyte():
    assert blocks(b"x") == 1
    assert blocks(b"x" * 512) == 1
    assert blocks(b"x" * 513) == 2


def test_daily_total_of_one_message_per_minute_is_near_2900_and_under_8000():
    agg = aggregate_minute(six_samples(worst=True), minute=T,
                           dataset_minute=pd.Timestamp("2020-05-01 10:00"), cycle=1)
    per_day = 1440 * blocks(encode(agg))
    assert per_day <= 2 * 1440
    assert per_day < 8000


def test_budget_refuses_beyond_limit_and_records_shortfall(tmp_path):
    b = Budget(tmp_path / "budget.json", daily_blocks=5)
    day = pd.Timestamp("2026-12-01 12:00", tz="UTC")
    assert b.try_spend(2, day)
    assert b.try_spend(2, day)
    assert not b.try_spend(2, day)
    assert b.shortfall(day) == 2
    # a new UTC day resets the counter
    assert b.try_spend(2, day + pd.Timedelta(days=1))
    # state survives a restart
    b2 = Budget(tmp_path / "budget.json", daily_blocks=5)
    assert b2.used(day + pd.Timedelta(days=1)) == 2


def test_outbox_keeps_messages_until_acknowledged(tmp_path):
    ob = Outbox(tmp_path / "gw.sqlite")
    for i in range(3):
        ob.put(f"2026-12-01T10:0{i}:00Z", {"t": f"m{i}"})
    assert ob.depth() == 3
    batch = ob.peek(2)
    assert [m["t"] for _, m in batch] == ["m0", "m1"]
    ob.ack([batch[0][0]])
    assert ob.depth() == 2
    ob2 = Outbox(tmp_path / "gw.sqlite")
    assert [m["t"] for _, m in ob2.peek(10)] == ["m1", "m2"]


def test_outbox_assigns_increasing_sequence_numbers_and_ignores_duplicate_minutes(tmp_path):
    ob = Outbox(tmp_path / "gw.sqlite")
    ob.put("2026-12-01T10:00:00Z", {"t": "a"})
    ob.put("2026-12-01T10:00:00Z", {"t": "a-again"})
    ob.put("2026-12-01T10:01:00Z", {"t": "b"})
    msgs = ob.peek(10)
    assert [m["t"] for _, m in msgs] == ["a", "b"]
    assert msgs[0][1]["seq"] < msgs[1][1]["seq"]
    assert ob.last_minute() == "2026-12-01T10:01:00Z"


def test_minutes_closed_only_before_watermark():
    samples = six_samples(T) + six_samples(T + pd.Timedelta(minutes=1))
    closed = minutes_closed(samples, watermark=T + pd.Timedelta(minutes=1, seconds=30))
    assert list(closed) == [T]


def test_resend_from_queues_sent_messages_again(tmp_path):
    ob = Outbox(tmp_path / "gw.sqlite")
    for i in range(4):
        ob.put(f"2026-12-01T10:0{i}:00Z", {"t": f"m{i}"})
    ob.ack([s for s, _ in ob.peek(10)])
    assert ob.depth() == 0
    assert ob.resend_from("2026-12-01T10:02:00Z") == 2
    assert [m["t"] for _, m in ob.peek(10)] == ["m2", "m3"]
