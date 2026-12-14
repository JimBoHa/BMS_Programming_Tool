"""Dual-path fan proof tests on authored point lists and native application peers."""

from copy import deepcopy

import pytest
from bacpypes3.primitivedata import Enumerated
from bms_tool import native_inline_draft as draft
from bms_tool import native_inline_grouped_valve as valve
from bms_tool import native_inline_valve_observation as running
from bms_tool.moi_identity import MoiIdentity

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_grouped import FIRST, capture, original
from .test_native_inline_grouped_readback import check_receipt, control
from .test_native_parallel_grouped import installed


def trace(requested, proven):
    samples = control()
    for x in samples:
        x.update(
            fan_command=requested,
            fan_contact=proven,
            fan_requested=requested,
            fan_proven=proven,
            temperature_proof=x["duct"] < 125,
            heat_enable=True,
            flow_proof=x["mean"] >= 30,
        )
        if requested != proven:
            x.update(proposed_valve=0.0, permit=False)
        elif requested:
            x["permit"] = x["temperature_proof"]
            x["proposed_valve"] = min(
                x["demand"], max(0, 10 * (125 - x["duct"])), 5 * int(x["requested"])
            )
        x["actual_valve"] = x["proposed_valve"]
    return samples, {k: [] for k in samples[0] if k not in ("requested", "received")}


@pytest.mark.parametrize(
    "command,current", [(False, False), (True, False), (False, True), (True, True)]
)
def test_independent_contact_and_command_under_connected_demand(command, current):
    rows, signals = trace(command, current)
    result = running.compare(rows, signals, [])
    assert result["status"] == "matched", result
    assert not result["permissions"]["inconsistent_reads"]
    assert (
        result["protection"]["fan"]["proven_running"] > 0
        if command and current
        else not result["protection"]["fan"]["proven_running"]
    )
    altered = deepcopy(rows)
    altered[21]["fan_proven"] = not current
    assert running.compare(altered, signals, [])["status"] == "mismatch"
    altered = deepcopy(rows)
    altered[-5].update(permit=True, proposed_valve=31.0, actual_valve=31.0)
    assert running.compare(altered, signals, [])["status"] == "mismatch"
    if command != current:
        altered = deepcopy(rows)
        altered[44].update(permit=True, proposed_valve=2.0, actual_valve=2.0)
        assert running.compare(altered, signals, [])["status"] == "mismatch"


@pytest.mark.parametrize(
    "command,current,reason",
    [
        (False, False, "primary_flow_below_threshold"),
        (True, False, "fan_current_missing"),
        (False, True, "fan_current_unexpected"),
        (True, True, None),
    ],
)
def test_isolated_air_lockout_groups_index_the_observed_command(command, current, reason):
    rows, keys = trace(command, current)
    result = running.compare(rows, keys, [])
    assert result["status"] == "matched"
    proof = result["permissions"]
    groups = proof["air_lockout_indices"]
    observed = [i for indices in groups.values() for i in indices]
    assert len(set(observed)) == len(observed) == proof["flow_lockout"]
    assert {k for k, indices in groups.items() if indices} == ({reason} if reason else set())
    if reason is not None:
        assert 10 in groups[reason]  # low primary flow
        assert (44 in groups[reason]) == (command != current)  # above threshold
    assert not set(observed).intersection(result["settling_reads"])
    assert all(rows[i]["temperature_proof"] and rows[i]["actual_valve"] == 0 for i in observed)
    assert not result["physical_position_verified"]


@pytest.mark.parametrize(
    "edit",
    [
        {"heat_enable": False},
        {"temperature_proof": False, "duct": 126.0},
        {"ready": False, "count": 0.0, "mean": 0.0, "flow_proof": False},
        {"permit": True},
        {"actual_valve": 1.0},
        {"proposed_valve": 1.0},
        {"flow_proof": False},
        {"closing_clock": 1},
    ],
)
def test_do_not_credit_unsettled_or_competing_fan_proof(edit):
    rows, keys = trace(True, False)
    rows[44].update(edit)
    evidence = running.compare(rows, keys, [])["permissions"]["air_lockout_indices"]
    assert 43 in evidence["fan_current_missing"]
    assert all(44 not in indices for indices in evidence.values())


@pytest.mark.parametrize("field", ["fan_requested", "fan_proven"])
def test_conversion_mismatch_does_not_identify_a_physical_contact_failure(field):
    rows, keys = trace(True, False)
    rows[44][field] = not rows[44][field]
    result = running.compare(rows, keys, [])
    assert result["status"] == "mismatch"
    groups = result["permissions"]["air_lockout_indices"]
    assert groups["fan_conversion_mismatch"] == [44]
    assert 44 not in groups["fan_current_missing"]


def test_stopped_fan_and_inline_use_the_same_primary_lockout():
    rows, keys = trace(False, False)
    for row in rows:
        row["demand"] = row["demand"] if row["permit"] else 0.0
    parallel = running.compare(rows, keys, [])
    for key in ("fan_command", "fan_contact", "fan_requested", "fan_proven"):
        del keys[key]
        for row in rows:
            del row[key]
    inline = running.compare(rows, keys, [])
    assert parallel["status"] == inline["status"] == "matched"
    assert parallel["permissions"] == inline["permissions"]
    assert inline["permissions"]["air_lockout_indices"]["primary_flow_below_threshold"]
    assert inline["low_flow_with_demand"] == 0


def test_no_inferred_cause_without_permission_signals():
    rows, keys = trace(True, False)
    for field in running.PERMISSIONS:
        del keys[field]
        for row in rows:
            del row[field]
    result = running.compare(rows, keys, [])
    assert "permissions" not in result
    assert result["protection"]["fan"]["disagreement"] > 0


@pytest.mark.asyncio
async def test_observed_parallel_fan_to_single_wire_and_verified_return(native_link, monkeypatch):
    peer, _, _, service, target = native_link
    result, source, baseline = await installed(native_link, monkeypatch)
    graph = result["intent"]["compilation"]
    peer.grouped_settings = {x["object"]: name for name, x in graph["new_avs"].items()}
    expected, review = draft.from_captures(
        service,
        draft.RetainedDraft(
            **target,
            **source,
            operation_id="fan-local-control",
            parallel_fan=True,
            first_instance=FIRST,
            prototype_source="built-in",
            layout="ordered-activities",
            sampling="alternating-pulses",
            purpose="control",
            include_identifier_counts=True,
        ),
    )
    prior = peer.files.copy()
    live = await capture(service, target, "before-parallel-valve")

    async def activate(proof, tick):
        peer.budget[1292] = len(MoiIdentity(prior[3]).records) + 31
        options = valve.ValveReview(
            **target,
            **live,
            operation_id="parallel-valve-review",
            observation_receipt_id=result["intent"]["id"],
            observation_sha256=proof["evidence_sha256"],
            control_draft_sha256=review["review_sha256"],
            parallel_fan=True,
        )
        with pytest.raises(ValueError, match="parallel fan"):
            await valve.review(service, options.model_copy(update={"parallel_fan": False}))
        peer.changes[3, 85] = Enumerated(1)
        with pytest.raises(ValueError, match="fan|idle|inactive"):
            await valve.review(service, options)
        del peer.changes[3, 85]
        mark = len(peer.events)
        plan = await valve.review(service, options)
        assert plan["compilation"]["parallel_fan"] is True
        assert plan["compilation"]["added_objects"] == []
        assert plan["compilation"]["identifier_counts"]["added"] == 0
        assert len(plan["compilation"]["connections"]) == 1
        assert plan["live_review"]["confirmed_absent"] == 0
        assert not any(item[0] == "state" for item in peer.events[mark:]) and peer.files == prior
        peer.decode_image(expected)
        apply = valve.ValveApply(
            operation_id="connect-verified-parallel",
            token=plan["token"],
            review_sha256=plan["review_sha256"],
            valve_connection_confirmed=True,
            application_transfer_confirmed=True,
        )
        receipt = await service.apply_reviewed(apply, default_edit=False, inline_kind=valve.KIND)
        assert receipt["result"]["status"] == "verified" and not receipt["pending"], receipt[
            "result"
        ]
        assert valve.reconstruct(service, receipt["intent"]) == expected == peer.files[3]
        tick.connected_valve = True
        tick.permission_inputs = True
        reading = await running.observe(
            service,
            running.ValveObservation(
                **target,
                operation_id="connected-parallel-fan",
                receipt_id=receipt["intent"]["id"],
                include_permission_inputs=True,
                include_network_inputs=True,
            ),
        )
        assert reading["comparison"]["status"] == "matched", reading["comparison"]
        assert reading["comparison"]["protection"]["fan"]["proven_running"] == 0
        assert reading["read_only"] and not reading["comparison"]["physical_position_verified"]

    await check_receipt(peer, service, target, monkeypatch, result, after_proof=activate)
    await original(service, peer, target, "fan-connected", source, baseline)


@pytest.mark.parametrize("model", ["FX-PCV1630-0", "MS-VMA1630-0"])
def test_parallel_connection_preserves_parameters_and_prevents_mixed_proof(model):
    from types import SimpleNamespace

    from bms_tool.native_inline_sequence import _wire

    from .test_native_parallel_grouped import inputs

    _, files, _, _ = inputs(model=model)
    opts = SimpleNamespace(parallel_fan=True, first_instance=FIRST, sampling="alternating-pulses")
    observed, _ = draft.reviewed_draft(files, opts, "observe")
    connected, result = draft.reviewed_draft(files, opts, "control")
    proof = result["comparison"]
    graph = result["compilation"]
    current = {**files, 3: observed}
    payload, summary = valve.connect(current, observed, connected, graph, parallel_proof=proof)
    assert MoiIdentity(payload).data == MoiIdentity(connected).data
    assert summary["expanded_increase"] == len(_wire(*proof["after"])) - len(
        _wire(*proof["before"])
    )
    assert summary["added_objects"] == [] and summary["parallel_fan"] is True
    assert len(summary["connections"]) == 1
    with pytest.raises(ValueError, match="running program"):
        valve.connect(files, observed, connected, graph, parallel_proof=proof)
    for change in (
        {"changed_connections": 2},
        {"destination": "SF-C"},
        {"fan_wiring_unchanged": False},
        {"controlled_sha256": "a" * 64},
        {"observed_sha256": "a" * 64},
        {"after": proof["before"]},
    ):
        with pytest.raises(ValueError, match="parallel fan"):
            valve.connect(current, observed, connected, graph, parallel_proof={**proof, **change})
