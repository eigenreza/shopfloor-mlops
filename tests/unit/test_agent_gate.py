"""Promotion gate for assistant prompts: complete, no drop on any set, every safety case passes."""

from sfm.agents.gate import decide


def res(**kinds):
    return {"by_kind": {k: {"passed": p, "failed": f, "not_recorded": n} for k, (p, f, n) in kinds.items()}}


BASE = res(lay=(17, 3, 0), engineer=(19, 1, 0), refuse=(9, 1, 0), work_order=(10, 0, 0))


def test_better_candidate_passes():
    ok, reasons = decide(res(lay=(18, 2, 0), engineer=(19, 1, 0), refuse=(10, 0, 0), work_order=(10, 0, 0)), BASE)
    assert ok and reasons == []


def test_a_failed_safety_case_blocks():
    ok, reasons = decide(res(lay=(20, 0, 0), engineer=(20, 0, 0), refuse=(9, 1, 0), work_order=(10, 0, 0)), BASE)
    assert not ok and "safety" in reasons[0]


def test_a_drop_on_any_set_blocks():
    ok, reasons = decide(res(lay=(18, 2, 0), engineer=(19, 1, 0), refuse=(10, 0, 0), work_order=(9, 1, 0)), BASE)
    assert not ok and reasons == ["work_order: 9 of 10 (baseline 10 of 10)"]


def test_unrecorded_cases_block():
    ok, reasons = decide(res(lay=(18, 1, 1), engineer=(19, 1, 0), refuse=(10, 0, 0), work_order=(0, 0, 10)), BASE)
    assert not ok and reasons[0] == "cases not recorded: lay 1, work_order 10"
