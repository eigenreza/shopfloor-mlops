"""Landing checks: contract validation, batch checks, quarantine and file naming."""

import copy
import json

from sfm.cloud.landing import LocalSink, check_batch, land_batch


def msg(seq=1, minute="10:00", **over):
    m = {
        "v": 1, "k": "agg", "dev": "apu-01", "seq": seq,
        "t": f"2026-12-01T{minute}:00Z", "dt": f"2020-05-01T{minute}:00", "cyc": 1, "n": 6,
        "a": {"tp2": [9.0, 8.5, 9.5, 9.1], "tp3": [9.2, 9.1, 9.3, 9.2],
              "oil": [60.0, 59.0, 61.0, 60.5], "cur": [4.0, 3.9, 4.1, 4.0]},
        "d": {"comp": [0.5, 3], "mpg": [0.0, 0]},
    }
    m.update(over)
    return m


def test_valid_batch_passes():
    rep = check_batch([msg(1, "10:00"), msg(2, "10:01")])
    assert rep.ok
    assert rep.good == 2 and rep.bad == 0


def test_contract_violation_is_reported_with_reason():
    bad = msg(2, "10:01")
    del bad["dt"]
    rep = check_batch([msg(1), bad])
    assert not rep.ok
    assert rep.bad == 1
    assert any("dt" in r for r in rep.reasons)


def test_unknown_signal_is_rejected():
    bad = msg()
    bad["a"]["xyz"] = [1, 1, 1, 1]
    assert not check_batch([bad]).ok


def test_mean_outside_min_max_fails_quality_check():
    bad = msg()
    bad["a"]["tp2"] = [11.0, 8.5, 9.5, 9.1]
    rep = check_batch([bad])
    assert not rep.ok
    assert any("between min and max" in r for r in rep.reasons)


def test_physically_impossible_value_fails():
    bad = msg()
    bad["a"]["oil"] = [500.0, 500.0, 500.0, 500.0]
    rep = check_batch([bad])
    assert not rep.ok
    assert any("oil" in r for r in rep.reasons)


def test_duplicate_minute_in_batch_fails():
    rep = check_batch([msg(1, "10:00"), msg(2, "10:00")])
    assert not rep.ok
    assert any("duplicate" in r for r in rep.reasons)


def test_good_batch_lands_with_idempotent_name(tmp_path):
    sink = LocalSink(tmp_path)
    good = [msg(1, "10:00"), msg(2, "10:01")]
    f1 = land_batch(good, sink)
    f2 = land_batch(copy.deepcopy(good), sink)
    path = "landing/telemetry/date=2026-12-01/apu-01-000000000001-000000000002.json"
    assert f1 == f2 == [{"area": "landing", "path": path, "messages": 2}]
    lines = (tmp_path / path).read_text().splitlines()
    assert [json.loads(x)["seq"] for x in lines] == [1, 2]


def test_bad_messages_go_to_quarantine_and_good_ones_still_land(tmp_path):
    sink = LocalSink(tmp_path)
    files = land_batch([msg(1, "10:00"), msg(2, "10:01", n=0), msg(3, "10:02")], sink)
    areas = {f["area"]: f for f in files}
    assert areas["landing"]["messages"] == 2
    assert areas["quarantine"]["messages"] == 1
    q = areas["quarantine"]["path"]
    assert q == "quarantine/telemetry/date=2026-12-01/apu-01-000000000002-000000000002.json"
    report = json.loads((tmp_path / (q + ".report.json")).read_text())
    assert report["bad"] == 1 and any("seq 2" in r for r in report["reasons"])


def test_empty_batch_is_a_no_op(tmp_path):
    assert land_batch([], LocalSink(tmp_path)) == []
