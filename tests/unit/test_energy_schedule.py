"""Production scheduling as a mixed-integer program (HiGHS)."""

import numpy as np
import pytest

from sfm.energy.schedule import Batch, plan, schedule_cost

SLOTS = 96  # 15-minute slots in a day


def flat_prices(v=1.0):
    return np.full(SLOTS, v)


def test_moves_a_batch_to_the_cheapest_window_it_may_use():
    prices = flat_prices(1.0)
    prices[40:48] = 0.2           # cheap from 10:00 to 12:00
    b = [Batch("b1", usual_start=16, slots=8, kwh_per_slot=50.0, earliest=0, latest=SLOTS - 8)]
    r = plan(prices, b, base_load=np.zeros(SLOTS), power_cap_kwh=1000, max_parallel=2)
    assert r.starts["b1"] == 40
    assert r.cost < schedule_cost(prices, b, {"b1": 16})


def test_respects_the_flexibility_window():
    prices = flat_prices(1.0)
    prices[80:88] = 0.1           # cheap at 20:00, outside the window
    b = [Batch("b1", usual_start=16, slots=8, kwh_per_slot=50.0, earliest=12, latest=20)]
    r = plan(prices, b, base_load=np.zeros(SLOTS), power_cap_kwh=1000, max_parallel=2)
    assert 12 <= r.starts["b1"] <= 20


def test_respects_parallel_limit_and_power_cap():
    prices = flat_prices(1.0)
    prices[40:48] = 0.1
    batches = [Batch(f"b{i}", usual_start=8 * i, slots=8, kwh_per_slot=50.0, earliest=0, latest=SLOTS - 8)
               for i in range(4)]
    r = plan(prices, batches, base_load=np.full(SLOTS, 20.0), power_cap_kwh=130, max_parallel=3)
    running = np.zeros(SLOTS)
    for b in batches:
        s = r.starts[b.id]
        running[s:s + b.slots] += 1
    assert running.max() <= 2     # the power cap allows only two at once (20 + 2 x 50 = 120)
    load = 20.0 + 50.0 * running
    assert load.max() <= 130


def test_never_worse_than_the_usual_schedule():
    rng = np.random.default_rng(1)
    prices = rng.uniform(0.2, 2.0, SLOTS)
    batches = [Batch(f"b{i}", usual_start=10 + 12 * i, slots=8, kwh_per_slot=40.0,
                     earliest=max(0, 10 + 12 * i - 12), latest=min(SLOTS - 8, 10 + 12 * i + 12)) for i in range(6)]
    usual = {b.id: b.usual_start for b in batches}
    r = plan(prices, batches, base_load=np.zeros(SLOTS), power_cap_kwh=1000, max_parallel=2)
    assert r.cost <= schedule_cost(prices, batches, usual) + 1e-9
    assert r.status == "optimal"


def test_infeasible_problem_falls_back_to_the_usual_schedule():
    prices = flat_prices()
    b = [Batch("b1", usual_start=0, slots=8, kwh_per_slot=500.0, earliest=0, latest=0)]
    r = plan(prices, b, base_load=np.zeros(SLOTS), power_cap_kwh=100, max_parallel=1)
    assert r.status == "infeasible, usual schedule kept"
    assert r.starts == {"b1": 0}
    assert r.cost == pytest.approx(schedule_cost(prices, b, {"b1": 0}))
