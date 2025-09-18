"""Replay time mapping and cycle labelling."""

import pandas as pd
import pytest

from sfm.common.replay import ReplayClock

GO_LIVE = pd.Timestamp("2026-12-01 00:00", tz="UTC")
START = pd.Timestamp("2020-05-01 00:00")
END = pd.Timestamp("2020-09-01 04:00")


@pytest.fixture
def clock():
    return ReplayClock(go_live=GO_LIVE, dataset_start=START, dataset_end=END)


def test_go_live_maps_to_dataset_start(clock):
    pos = clock.position(GO_LIVE)
    assert pos.dataset_time == START
    assert pos.cycle == 1


def test_real_speed_offset(clock):
    pos = clock.position(GO_LIVE + pd.Timedelta(days=29, hours=23, minutes=30))
    assert pos.dataset_time == pd.Timestamp("2020-05-30 23:30")
    assert pos.cycle == 1


def test_wraps_to_cycle_two_after_dataset_end(clock):
    span = END - START
    pos = clock.position(GO_LIVE + span + pd.Timedelta(hours=1))
    assert pos.cycle == 2
    assert pos.dataset_time == START + pd.Timedelta(hours=1)
    assert pos.label == "Replay cycle 2"


def test_before_go_live_is_rejected(clock):
    with pytest.raises(ValueError):
        clock.position(GO_LIVE - pd.Timedelta(seconds=1))


def test_replay_time_of_dataset_time_round_trips(clock):
    when = GO_LIVE + pd.Timedelta(days=50, minutes=7)
    pos = clock.position(when)
    assert clock.replay_time(pos.dataset_time, cycle=pos.cycle) == when


def test_window_spanning_the_wrap_splits_in_two(clock):
    span = END - START
    a = GO_LIVE + span - pd.Timedelta(minutes=30)
    b = GO_LIVE + span + pd.Timedelta(minutes=30)
    parts = clock.dataset_windows(a, b)
    assert parts == [
        (1, END - pd.Timedelta(minutes=30), END),
        (2, START, START + pd.Timedelta(minutes=30)),
    ]
