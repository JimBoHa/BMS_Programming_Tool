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
