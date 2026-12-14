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


def permission_commands():
    rows = commands()
    for row in rows:
        row.update(
            heat_enable=True,
            flow_proof=row["mean"] >= row["threshold"],
            temperature_proof=row["duct"] < row["limit"],
        )
        if not row["permit"]:
            row["demand"] = 0
    return rows, {k: None for k in rows[0] if k not in ("requested", "received")}


def test_loop_demand_can_drop_during_a_proven_lockout():
    rows, keys = permission_commands()
    report = running.compare(rows, keys, [])
    assert report["status"] == "matched" and report["low_flow_with_demand"] == 0
    proof = report["permissions"]
    assert proof["flow_lockout"] > 0 and proof["temperature_lockout"] > 0
    assert not proof["inconsistent_reads"] and not proof["heating_disabled"]
    assert not report["physical_position_verified"]


def test_upstream_disable_does_not_prove_a_lockout():
    rows, keys = permission_commands()
    for row in rows:
        if not row["flow_proof"]:
            row["heat_enable"] = False
    proof = running.compare(rows, keys, [])["permissions"]
    assert proof["flow_lockout"] == 0 and proof["heating_disabled"] > 0


@pytest.mark.parametrize("flag", ["heat_enable", "flow_proof", "temperature_proof"])
def test_false_permission_cannot_explain_an_enabled_command(flag):
    rows, keys = permission_commands()
    rows[64][flag] = False
    result = running.compare(rows, keys, [])
    assert result["status"] == "mismatch"
    assert result["permissions"]["inconsistent_reads"] == [64]
    rows[64][flag] = 0
    with pytest.raises(ValueError):
        running.compare(rows, keys, [])


def test_no_partial_permission_set():
    rows, keys = permission_commands()
    del keys["heat_enable"]
    for row in rows:
        del row["heat_enable"]
    with pytest.raises(ValueError, match="permission"):
        running.compare(rows, keys, [])


def test_both_protections_active_cannot_isolate_either_cause():
    rows, keys = permission_commands()
    for row in rows:
        if not row["permit"]:
            row.update(mean=0, duct=130, flow_proof=False, temperature_proof=False)
    result = running.compare(rows, keys, [])
    proof = result["permissions"]
    assert proof["flow_lockout"] == proof["temperature_lockout"] == 0
    assert proof["combined_lockout"] > 0


def adjusted_control():
    rows, keys = permission_commands()
    for row in rows:
        row.update(threshold=40.0, limit=120.0, duct=row["duct"] - 5)
    settings = running.readback.ExpectedValveSettings(lockout_cfm=40, max_da_t_f=120)
    return rows, keys, settings


def test_adjusted_comparison_requires_both_expected_values():
    rows, keys, settings = adjusted_control()
    before = deepcopy(rows)
    original = running.compare(rows, keys, [])
    assert original["status"] == "mismatch"
    assert original["protection"]["errors"] == {"tuning_changed": len(rows)}
    assert "expected_settings" not in original
    declared = running.compare(rows, keys, [], expected_settings=settings)
    assert declared["status"] == "matched"
    assert declared["protection"]["taper_reads"] > 0
    assert declared["permissions"]["flow_lockout"] > 0
    assert declared["permissions"]["temperature_lockout"] > 0
    assert declared["expected_settings"] == {"lockout_cfm": 40, "max_da_t_f": 120}
    assert not declared["physical_position_verified"] and rows == before
    assert (
        running.compare(rows[:16], keys, [], expected_settings=settings)["status"] == "inconclusive"
    )


@pytest.mark.parametrize("key,value", [("limit", 119.5), ("threshold", 39.75)])
@pytest.mark.parametrize("transition", [True, False])
def test_detect_single_setting_change_during_recording(key, value, transition):
    rows, keys, settings = adjusted_control()
    row = rows[43]
    row[key] = value
    if transition:
        row["closing_clock"] -= 1
    result = running.compare(rows, keys, [], expected_settings=settings)
    assert result["status"] == "mismatch"
    assert result["protection"]["errors"]["tuning_changed"] == 1


@pytest.mark.parametrize("field", ["lockout_cfm", "max_da_t_f"])
@pytest.mark.parametrize("value", [True, "90", 0, -5, float("nan"), float("inf"), 1e-80, 1e120])
def test_adjusted_values_must_be_positive_finite_reals(field, value):
    with pytest.raises(ValueError):
        running.readback.ExpectedValveSettings.model_validate(
            {"lockout_cfm": 35, "max_da_t_f": 121, field: value}
        )


@pytest.mark.parametrize(
    "pair",
    [
        {},
        {"lockout_cfm": 35},
        {"max_da_t_f": 121},
        {"lockout_cfm": 35, "max_da_t_f": 121, "allow_drift": True},
    ],
)
def test_no_partial_pairs_or_tolerance_flags(pair):
    with pytest.raises(ValueError):
        running.readback.ExpectedValveSettings.model_validate(pair)


def test_compare_fractional_settings_at_their_wire_precision():
    import struct

    rows, keys, _ = adjusted_control()
    settings = running.readback.ExpectedValveSettings(lockout_cfm=39.9, max_da_t_f=120)
    real = struct.unpack(">f", struct.pack(">f", 39.9))[0]
    for row in rows:
        row["threshold"] = real
    result = running.compare(rows, keys, [], expected_settings=settings)
    assert result["status"] == "matched" and result["expected_settings"]["lockout_cfm"] == real
    rows[-1]["threshold"] = struct.unpack(">f", struct.pack(">f", 39.900005))[0]
    assert running.compare(rows, keys, [], expected_settings=settings)["status"] == "mismatch"


def test_explicit_settings_never_apply_to_an_unconnected_proposal():
    rows, keys, settings = adjusted_control()
    with pytest.raises(ValueError, match="connected valve"):
        running.readback.compare_control(rows, keys, expected_settings=settings)
    with pytest.raises(ValueError, match="connected valve"):
        running.compare(rows, keys, [], expected_settings=settings.model_dump())


def test_tuned_recording_keeps_command_and_permission_checks():
    rows, keys, settings = adjusted_control()
    rows[70].update(actual_valve=95, proposed_valve=95)
    rows[-1].update(temperature_proof=True, permit=True)
    result = running.compare(rows, keys, [], expected_settings=settings)
    assert result["status"] == "mismatch"
    assert result["protection"]["errors"]["above_allowed"] > 0
    assert result["protection"]["errors"]["unsafe_permission"] > 0
    assert result["permissions"]["inconsistent_reads"] == [len(rows) - 1]


@pytest.mark.parametrize(
    "command,current", [(True, False), (False, True), (False, False), (True, True)]
)
def test_adjusted_settings_keep_independent_fan_proof(command, current):
    from .test_native_parallel_connection import trace

    rows, keys = trace(command, current)
    settings = running.readback.ExpectedValveSettings(lockout_cfm=36, max_da_t_f=120)
    for row in rows:
        row.update(threshold=36, limit=120, duct=row["duct"] - 5)
    result = running.compare(rows, keys, [], expected_settings=settings)
    assert result["status"] == "matched"
    assert result["protection"]["fan"]["disagreement"] == (len(rows) if command != current else 0)
    if command != current:
        assert result["permissions"]["flow_lockout"] > 0


@pytest.mark.parametrize("low_gain", [True, False])
def test_adjusted_observation_respects_the_compiled_response(low_gain):
    from bms_tool.native_discharge_response import EARLY, LOW_GAIN

    response = LOW_GAIN if low_gain else EARLY
    rows, keys, settings = adjusted_control()
    for r in rows:
        elapsed = int(r["requested"]) - 11
        cap = (0.8 if low_gain else 2.5) * (120 - r["duct"])
        value = min(max(0, elapsed / 8), max(0, cap)) if r["permit"] else 0
        r.update(proposed_valve=value, actual_valve=value)
    assess = running.readback.assessment(response.fields(), running.compare)
    report = assess(rows, keys, [], expected_settings=settings)
    assert report["status"] == "matched"
    assert report["discharge_observation"]["status"] == "above-limit"
    assert report["discharge_observation"]["maximum_excess_f"] == 1
    rows[71].update(duct=119.75, proposed_valve=2, actual_valve=2)
    assert assess(rows, keys, [], expected_settings=settings)["protection"]["errors"][
        "above_allowed"
    ]


def test_expected_settings_are_absent_from_transfer_and_proposal_models():
    for schema in (
        running.readback.GroupedReadback,
        running.valve.ValveReview,
        running.valve.ValveApply,
    ):
        assert "expected_settings" not in schema.model_fields
        assert schema.model_config["extra"] == "forbid"


def routed_commands(duration=1.25):
    rows = []
    for index in range(48):
        start = index * 1.5
        if index > 20:
            start += max(0, duration - 1.25)
        row = limits(start)
        row.update(
            requested=start,
            received=start + (duration if index == 20 else 1.25),
            mean=75,
            duct=120,
            permit=True,
            proposed_valve=50,
            actual_valve=50,
        )
        rows.append(row)
    return rows


@pytest.mark.parametrize("duration", [1.0, 5.0])
def test_connected_output_uses_controller_brackets_on_slow_route(duration):
    rows = routed_commands(duration)
    result = running.compare(rows, limits(0), [])
    assert result["status"] == "matched"
    assert result["settled_reads"] == 45
    assert result["protection"]["stable_reads"] == 48
    assert result["protection"]["taper_reads"] == 48
    assert not result["physical_position_verified"]
    # No relaxed timing in a review that can authorize a connection.
    original = running.readback.compare_control(rows, limits(0))
    assert original["stable_reads"] == 0 and original["status"] != "matched"


def test_slow_reply_with_changed_countdown_is_not_evidence():
    rows = routed_commands()
    rows[20]["closing_clock"] -= 1
    result = running.compare(rows, limits(0), [])
    assert result["changing_reads"] == [20]
    assert result["protection"]["stable_reads"] == 47
    assert result["settled_reads"] == 44


def test_slow_reply_over_five_seconds_is_an_interruption():
    result = running.compare(routed_commands(5.001), limits(0), [])
    assert result["status"] == "mismatch"
    assert result["protection"]["errors"] == {"observation_interruption": 1}
    assert result["changing_reads"] == [20]


def test_slow_read_detects_command_and_limiter_faults():
    rows = routed_commands()
    rows[12]["actual_valve"] = 51
    rows[20]["duct"] = 125
    result = running.compare(rows, limits(0), [])
    assert result["status"] == "mismatch"
    assert result["command_mismatches"] == [12]
    assert result["protection"]["errors"]["above_allowed"] == 1


def test_repeated_frozen_countdown_cannot_prove_progress():
    rows = routed_commands()
    for row in rows:
        row.update(clock=40, closing_clock=40)
    result = running.compare(rows, limits(0), [])
    assert result["status"] == "mismatch"
    assert result["protection"]["errors"]["clock_disagreement"] > 0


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
