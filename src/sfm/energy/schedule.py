"""Production scheduling: move flexible energy-heavy batches to cheaper hours.

Mixed-integer program, solved with HiGHS (scipy.optimize.milp):
- one binary variable per batch and allowed start slot (15-minute slots);
- each batch starts exactly once, inside its flexibility window;
- at most `max_parallel` batches run at once;
- the plant's other load plus the batches never exceeds the power cap in any slot;
- objective: the electricity cost of the batches.
If the problem has no feasible solution, the usual schedule is kept and the result says so.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp


@dataclass(frozen=True)
class Batch:
    id: str
    usual_start: int
    slots: int
    kwh_per_slot: float
    earliest: int
    latest: int


@dataclass
class Plan:
    starts: dict[str, int]
    cost: float
    status: str


def schedule_cost(prices: np.ndarray, batches: list[Batch], starts: dict[str, int]) -> float:
    return float(sum(prices[s:s + b.slots].sum() * b.kwh_per_slot
                     for b in batches for s in [starts[b.id]]))


def plan(prices: np.ndarray, batches: list[Batch], base_load: np.ndarray, power_cap_kwh: float,
         max_parallel: int) -> Plan:
    n = len(prices)
    var = []  # (batch index, start slot)
    for i, b in enumerate(batches):
        for s in range(max(0, b.earliest), min(b.latest, n - b.slots) + 1):
            var.append((i, s))
    if not var:
        usual = {b.id: b.usual_start for b in batches}
        return Plan(usual, schedule_cost(prices, batches, usual), "infeasible, usual schedule kept")
    m = len(var)
    c = np.array([prices[s:s + batches[i].slots].sum() * batches[i].kwh_per_slot for i, s in var])
    rows, lo, hi = [], [], []
    for i in range(len(batches)):  # exactly one start per batch
        rows.append([1.0 if vi == i else 0.0 for vi, _ in var])
        lo.append(1)
        hi.append(1)
    for t in range(n):  # parallel limit and power cap per slot
        run = [1.0 if s <= t < s + batches[i].slots else 0.0 for i, s in var]
        rows.append(run)
        lo.append(0)
        hi.append(max_parallel)
        rows.append([r * batches[i].kwh_per_slot for r, (i, _) in zip(run, var)])
        lo.append(-np.inf)
        hi.append(power_cap_kwh - base_load[t])
    res = milp(c, constraints=LinearConstraint(np.array(rows), lo, hi), integrality=np.ones(m),
               bounds=Bounds(0, 1), options={"time_limit": 20})
    if res.x is None or res.status != 0:
        usual = {b.id: b.usual_start for b in batches}
        return Plan(usual, schedule_cost(prices, batches, usual), "infeasible, usual schedule kept")
    starts = {}
    for (i, s), x in zip(var, res.x):
        if x > 0.5:
            starts[batches[i].id] = s
    return Plan(starts, schedule_cost(prices, batches, starts), "optimal")
