"""Controller command observations. The peer does not simulate physical movement."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from bms_tool import native_inline_valve_observation as running

from .test_native_inline_grouped_readback import control, limits


def commands():
    rows = control()
    for row in rows:
        row["actual_valve"] = row["proposed_valve"]
    return rows


def test_controller_command_and_limiter_are_independent():
    result = running.compare(commands(), limits(0), [])
    assert result["status"] == "matched"
    assert result["settled_ranges"]["demand"] == [95, 95]
    # Demand is reached at second 30, before the duct enters the taper at second 33.
    assert result["settled_ranges"]["actual_valve"] == [0, 95]
    assert all(row["actual_valve"] == 40 for row in commands() if row["duct"] == 121)
    assert result["low_flow_with_demand"] >= 12
    assert result["protection"]["at_limit_reads"] > 0
    assert result["protection"]["positive_proposals"] > 0
    assert result["protection"]["taper_reads"] > 0
    assert not result["physical_position_verified"]
    assert not result["command_mismatches"]


@pytest.mark.parametrize("index", [14, 73, 90])
def test_correct_prediction_cannot_hide_different_command(index):
    rows = commands()
    rows[index]["actual_valve"] = 100
    report = running.compare(rows, limits(0), [])
    assert report["protection"]["status"] == "matched"
    assert report["status"] == "mismatch"
    assert report["command_mismatches"] == [index]


def test_missed_reply_cannot_supply_observations_or_erase_a_mismatch():
    rows = commands()
    rows[10]["actual_valve"] = 10
    del rows[13:18]
    report = running.compare(rows, limits(0), [[13, 6.5, 8.5]])
    assert report["command_mismatches"] == [10]
    assert report["status"] == "mismatch"
    assert report["protection"]["missed_polls"] == 1
    assert 13 in report["settling_reads"]
    with pytest.raises(ValueError, match="interval"):
        running.compare(rows, limits(0), [[13, 6.5, 9.4]])


def test_incomplete_or_moving_outputs_are_not_confirmed():
    rows = commands()
    assert running.compare(rows[:18], limits(0), [])["status"] == "inconclusive"
    for i, r in enumerate(rows):
        r.update(
            permit=True,
            mean=80,
            duct=96,
            demand=25 + i // 2,
            proposed_valve=25 + i // 2,
            actual_valve=25 + i // 2,
        )
    answer = running.compare(rows, limits(0), [])
    assert answer["protection"]["status"] == "matched"
    assert answer["settled_reads"] == 0 and not answer["settled_ranges"]
    assert answer["status"] == "inconclusive"


def test_last_change_must_settle_before_confirming():
    rows = commands()
    rows[-1].update(duct=115, mean=48, permit=True, proposed_valve=5, actual_valve=0)
    result = running.compare(rows, limits(0), [])
    assert result["protection"]["status"] == "matched"
    assert result["settled_reads"] >= 30 and result["awaiting_settled_command"]
    assert result["status"] == "inconclusive"


def test_actually_unsafe_limiter_never_confirms_a_matching_command():
    data = commands()
    data[3].update(proposed_valve=1, actual_valve=1)
    answer = running.compare(data, limits(0), [])
    assert answer["status"] == "mismatch"
    assert answer["protection"]["errors"]["above_allowed"]


@pytest.mark.parametrize(
    "key",
    [
        "id",
        "device",
        "target",
        "change_kind",
        "pending",
        "operational",
        "system_status",
        "status",
        "receipt_id",
        "native_sha256",
        "native_graph_verified",
        "controls_outputs",
    ],
)
def test_never_use_incomplete_mismatched_or_observation_only_receipts(key):
    receipt = {
        "pending": False,
        "intent": {
            "id": "active",
            "identity": {"device": "device,123"},
            "target": {},
            "change_kind": running.valve.KIND,
            "native_payload_sha256": "sha",
        },
        "result": {
            "operational": True,
            "system_status": 0,
            "status": "verified",
            "native_sha256": "sha",
            "receipt_id": "active",
            "preservation": {"native_graph_verified": True, "controls_outputs": True},
        },
    }
    options = SimpleNamespace(receipt_id="active", device="device,123")
    for item in (
        receipt,
        receipt["intent"],
        receipt["intent"]["identity"],
        receipt["result"],
        receipt["result"]["preservation"],
    ):
        if key in item:
            item[key] = "changed"
            break
    else:
        pytest.fail(key)
    native = SimpleNamespace(
        target=lambda body: {}, storage=SimpleNamespace(receipt=lambda rid: deepcopy(receipt))
    )
    with pytest.raises(ValueError, match="connection receipt"):
        running.reviewed(native, options)
