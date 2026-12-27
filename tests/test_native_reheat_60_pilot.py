"""Retained floating fan calculations must match the exact release and all six totals."""

import struct
from functools import partial

import pytest
from bacpypes3.primitivedata import Boolean, CharacterString, Real, Unsigned
from bms_tool import native_combined_observation as joint
from bms_tool import native_inline_grouped as group
from bms_tool import native_inline_grouped_valve as valve
from bms_tool import native_parallel_history as history
from bms_tool import native_parallel_totals as totals
from bms_tool import native_reheat_60_pilot as pilot
from bms_tool.moi_identity import MoiIdentity, seal
from bms_tool.native_inputs import archive, encoded, replace_properties
from bms_tool.native_snapshot_restore import merged

from . import test_native_parallel_observation as relay
from . import test_native_parallel_occupancy_history as occupancy
from . import test_native_parallel_totals as counters
from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_grouped_readback import check_receipt
from .test_native_parallel_occupancy_history import slot, with_occupancy
from .test_native_reheat_60 import FIRST, source


def backup():
    files = source(True)
    original = MoiIdentity(files[3])
    rows = [
        replace_properties(
            original, r, {3807: encoded(Boolean(True)), 2567: encoded(Boolean(True))}
        )
        if original.reader.scalar(r, 2390) == "HTG-EN"
        else original.data[r["offset"] : r["end_offset"]]
        for r in original.records
    ]
    files[3] = archive(original, rows)
    for cid, kind, instance in ((239, 4, 813), (242, 3, 812)):
        for pid, value in ((15, 6), (33, 75)):
            files[11] += struct.pack(
                ">HIHBBHHH", 16, kind << 22 | instance, pid, 0x6F, 2, cid, len(files[12]), 0
            )
            files[12] += slot(value)
    return files


def inputs():
    files = with_occupancy(backup())
    app = MoiIdentity(files[3])
    identity = {
        "vendor-identifier": 5,
        "object-name": app.summary()["name"],
        "model-name": pilot.MODEL,
        "firmware-revision": pilot.FIRMWARE,
        "device": f"device,{app.instance}",
    }
    req = group.GroupedReview(
        operation_id="fx60-grouped-observation",
        router="192.0.2.4",
        address="1:4",
        device=identity["device"],
        heat_proof="fan-status",
        zone_state=True,
        parallel_fan=True,
        sampling="alternating-pulses",
        combined_observation=True,
        combine_clock_observations=False,
        first_instance=FIRST,
        low_gain=False,
        early_taper=False,
        slow_routed_transfer=False,
        include_occupancy=True,
        fan_history_binding_sha256="a" * 64,
        capture_id="a" * 32,
        snapshot_sha256="b" * 64,
        draft_review_sha256="c" * 64,
        dnet=1,
    )
    return identity, files, req


def test_grouped_fx60_preserves_counter_history_and_floating_output():
    identity, files, req = inputs()
    points, saved, digest = totals.retained(files, identity, include_occupancy=True)
    cap = dict(
        id=req.capture_id,
        identity=identity,
        device=req.device,
        target={},
        source_identity_matches=True,
        evidence_sha256=req.snapshot_sha256,
    )
    reading = totals.compare_capture(cap, files, points, saved, digest, [saved, saved])
    req.fan_history_binding_sha256 = seal(reading)
    image, graph = group.compile_grouped(identity, files, req, joint.plan(req, identity, files))
    assert pilot.observation(identity, graph)
    assert graph["floating_valve"] == {"terminals": [2, 3], "stroke_seconds": 77.0}
    assert not pilot.observation(identity, {**graph, "old_wires_replaced": 1})
    assert not pilot.observation(identity, {**graph, "heat_proof": "fan-command"})
    output, change = history.grouped_copy(cap, files, reading, image, graph)
    assert image == output and change["fan_history"]["profile"] == history.UNCHANGED
    assert len(reading["samples"][0]) == 3


@pytest.mark.parametrize(
    "field,bad",
    [
        ("model-name", "MS-VMA1630-0"),
        ("firmware-revision", "6.2.0.1054"),
        ("device", "device,1"),
        ("vendor-identifier", 1),
        ("object-name", "wrong"),
    ],
)
def test_other_identity_cannot_use_an_fx60_backup(field, bad):
    identity, files, req = inputs()
    with pytest.raises(ValueError):
        pilot.grouped({**identity, field: bad}, files, req)


@pytest.mark.parametrize(
    "field,bad",
    [
        ("parallel_fan", False),
        ("zone_state", False),
        ("heat_proof", "fan-command"),
        ("combined_observation", False),
        ("include_occupancy", False),
        ("fan_history_binding_sha256", None),
    ],
)
def test_unproven_fx60_selection_is_rejected(field, bad):
    identity, files, req = inputs()
    setattr(req, field, bad)
    with pytest.raises(ValueError):
        pilot.grouped(identity, files, req)


@pytest.mark.asyncio
@pytest.mark.parametrize("activate", [False, True], ids=["observation", "control"])
async def test_retain_install_then_recover_floating_observation(native_link, monkeypatch, activate):
    peer, _, _, service, _ = native_link
    terminals = {
        31: CharacterString("BO OUT2,BO OUT3"),
        990: Unsigned(2),
        991: Unsigned(3),
        3478: Real(77),
    }
    monkeypatch.setattr(
        relay,
        "observation_peer",
        partial(relay.observation_peer, floating=terminals, firmware=pilot.FIRMWARE),
    )
    monkeypatch.setattr(counters, "files", lambda omit, model: backup())
    setup = counters.target_with_counter

    async def originals(link):
        result = await setup(link, release=pilot.FIRMWARE)
        for key in result[3]:
            result[3][key] = [6 if key[1] == 15 else 75]
        return result

    monkeypatch.setattr(counters, "target_with_counter", originals)
    req, plan, image, _ = await occupancy.exercise(
        native_link,
        monkeypatch,
        combined=True,
        unchanged=True,
        interlock={"heat_proof": "fan-status", "zone_state": True},
    )
    before = dict(peer.files)
    assert plan["compilation"]["fan_history"]["profile"] == history.UNCHANGED
    assert not plan["compilation"]["controls_outputs"]
    actual = await occupancy.group.install(service, plan, True)
    assert actual["result"]["status"] == "verified", actual["result"]
    assert actual["result"]["fan_history_readback"]["matched"]
    assert peer.files[3] == image == group.reconstruct(service, actual["intent"])
    if activate:
        actual = await connect_valve(native_link, monkeypatch, req, actual)
    original = merged(before)[0]
    peer.decode_image(original)
    candidate = await occupancy.paired.return_plan(service, req, actual)
    returned = await occupancy.paired.apply_return(service, candidate)
    assert returned["result"]["status"] == "verified", returned["result"]
    assert returned["result"]["fan_history_readback"]["matched"]
    assert peer.files[3] == original
    assert service.storage.load(req.capture_id)[1] == before


async def connect_valve(link, monkeypatch, req, applied):
    peer, _, _, service, target = link
    current = applied["intent"]["compilation"]
    peer.grouped_settings = {ref["object"]: key for key, ref in current["new_avs"].items()}
    desired, review = group.draft.from_captures(
        service,
        group.draft.RetainedDraft(
            **target,
            operation_id="fx60-control-draft",
            purpose="control",
            prototype_source="built-in",
            layout="ordered-activities",
            include_identifier_counts=True,
            parallel_fan=True,
            heat_proof="fan-status",
            zone_state=True,
            sampling=req.sampling,
            first_instance=req.first_instance,
            capture_id=req.capture_id,
            snapshot_sha256=req.snapshot_sha256,
        ),
    )
    peer.decode_image(desired)
    results = []

    async def activate(measurement, tick):
        joint.require_measurements(measurement)
        peer.budget[1292] = len(MoiIdentity(peer.files[3]).records) + 31
        source = await occupancy.group.tools.capture(service, target, "fx60-observed-program")
        opts = valve.ValveReview(
            **target,
            **source,
            operation_id="fx60-valve-review",
            observation_receipt_id=applied["intent"]["id"],
            observation_sha256=measurement["evidence_sha256"],
            control_draft_sha256=review["review_sha256"],
            parallel_fan=True,
            routed_valve_reads=True,
        )
        plan = await valve.review(service, opts)
        graph = plan["compilation"]
        assert graph["heat_proof"] == "fan-status" and len(graph["connections"]) == 1
        assert not graph["added_objects"]
        request = valve.ValveApply(
            operation_id="fx60-valve-apply",
            token=plan["token"],
            review_sha256=plan["review_sha256"],
            valve_connection_confirmed=True,
            application_transfer_confirmed=True,
            fan_history_confirmed=True,
        )
        result = await service.apply_reviewed(request, default_edit=False, inline_kind=valve.KIND)
        assert result["result"]["status"] == "verified" and not result["pending"], result["result"]
        assert result["result"]["fan_history_readback"]["matched"]
        assert valve.reconstruct(service, result["intent"]) == peer.files[3] == desired
        results.append(result)
        tick.connected_valve = True

    await check_receipt(
        peer,
        service,
        target,
        monkeypatch,
        applied,
        method="controller-time",
        centered=True,
        routed=True,
        after_proof=activate,
    )
    (result,) = results
    return result
