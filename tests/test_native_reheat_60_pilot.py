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

    timer = change["fan_history"]["measurement"]["points"]["temporary_occupancy"]
    counter = dict(
        object=timer["object"],
        property=33,
        saved_seconds=0,
        application_seconds=223,
        live_seconds=223,
    )
    intent = dict(identity=identity, compilation=change, change_kind=group.KIND)
    pilot.require_installed_timer(None, intent, counter)
    for key, value in (
        ("property", 15),
        ("object", points["fan_command"]),
        ("saved_seconds", 1),
        ("live_seconds", 222),
        ("application_seconds", 224),
    ):
        with pytest.raises(ValueError, match="isolated zero"):
            pilot.require_installed_timer(None, intent, {**counter, key: value})
    for different in (
        dict(change_kind="application-restore"),
        dict(identity={**identity, "model-name": "MS-VMA1630-0"}),
        dict(compilation={**change, "heat_proof": "fan-command"}),
        dict(compilation={**change, "fan_history": {}}),
    ):
        with pytest.raises(ValueError):
            pilot.require_installed_timer(None, {**intent, **different}, counter)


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
    req, plan, image, _ = await prepare_fx60(native_link, monkeypatch)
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


async def connect_valve(link, monkeypatch, req, applied, *, recover=None):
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
            heat_proof=req.heat_proof,
            low_gain=req.low_gain,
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
            low_gain=req.low_gain,
            routed_valve_reads=True,
        )
        plan = await valve.review(service, opts)
        graph = plan["compilation"]
        assert graph["heat_proof"] == req.heat_proof and len(graph["connections"]) == 1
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
        if recover:
            result = await recover(result)
        proof = result["latest_readback"] if recover else result["result"]
        assert proof["status"] == "verified" and not result["pending"], proof
        assert proof["fan_history_readback"]["matched"]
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


async def prepare_fx60(native_link, monkeypatch):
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
    return await occupancy.exercise(
        native_link,
        monkeypatch,
        combined=True,
        unchanged=True,
        interlock={"heat_proof": "fan-status", "zone_state": True},
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("activate", [False, True], ids=["observation", "control"])
async def test_installed_fx60_saved_time(native_link, monkeypatch, activate):
    from bms_tool import native_elapsed_checkpoint as timer

    from .test_native_elapsed_checkpoint import confirm
    from .test_native_measured_elapsed import missing_seconds

    peer, _, _, service, target = native_link
    req, plan, _, _ = await prepare_fx60(native_link, monkeypatch)
    if activate:
        observation = await occupancy.group.install(service, plan, True)
        assert observation["result"]["status"] == "verified" and not observation["pending"]
    sent = missing_seconds(peer, released=False, changes=6, seconds=223)

    async def recover(installed):
        assert (
            installed["pending"] and installed["result"]["counter_readback"]["saved_seconds"] == 0
        )
        rid = installed["intent"]["id"]
        again = await service.reconcile(receipt_id=rid, operation_id="read-fx60-unchanged-time")
        assert (
            again["pending"] and again["latest_readback"]["counter_readback"]["saved_seconds"] == 0
        )
        args = timer.InstalledReview(
            **target,
            operation_id="review-fx60-time",
            receipt_id=rid,
            expected_firmware=pilot.FIRMWARE,
            verify_inactive_priority_16=True,
        )
        before = dict(peer.files)
        with pytest.raises(ValueError, match="pending installation"):
            await timer.review(service, args.model_copy(update={"expected_firmware": "6.2.0.1054"}))
        review = await timer.review(service, args)
        assert review["expected_firmware"] == pilot.FIRMWARE and not sent
        assert review["counter"]["seconds"] == 223 and review["history"]["change_count"] == 6
        final = await timer.apply(service, confirm(review), installed=True)
        assert final["latest_readback"]["status"] == "verified" and not final["pending"]
        assert final["latest_readback"]["fan_history_readback"]["matched"]
        assert peer.files == {**before, 12: before[12][:-5] + slot(223)}
        with pytest.raises(ValueError):
            await timer.review(service, args)
        assert sent == [("binary-value,974", 33, None, None, 223)]
        return final

    if activate:
        await connect_valve(native_link, monkeypatch, req, observation, recover=recover)
    else:
        await recover(await occupancy.group.install(service, plan, True))


async def test_failed_fx_observation_retaining_its_identity(native_link, monkeypatch):
    from bacpypes3.apdu import ReadPropertyACK
    from bacpypes3.basetypes import DateTime, TimeStamp
    from bacpypes3.constructeddata import Any
    from bacpypes3.primitivedata import Date, ObjectIdentifier, Time
    from bms_tool import native_failed_start_return as recovery

    from .test_native_default_transfer import mutations
    from .test_native_failed_start_return import action

    peer, _, _, service, target = native_link
    req, plan, trial, _ = await prepare_fx60(native_link, monkeypatch)
    original = merged(dict(peer.files))[0]
    peer.decode_image(original)
    peer.mode = "not-operational"
    sent = await occupancy.group.install(service, plan, True)
    assert sent["pending"] and sent["result"]["protocol_accepted"]
    assert sent["result"]["system_status"] == 2
    assert peer.files[3] == trial
    rid = sent["intent"]["id"]
    previous = peer.do_ReadPropertyRequest
    enabled = True

    async def read(request):
        prop = str(request.propertyIdentifier)
        if (
            request.objectIdentifier == ObjectIdentifier((575, 1))
            and int(request.propertyIdentifier) == 673
        ):
            value = Boolean(enabled)
        elif prop == "last-restore-time":
            value = TimeStamp(dateTime=DateTime(date=Date("2020-01-03"), time=Time("03:04:05")))
        elif prop == "file-size":
            value = Unsigned(len(peer.files[3]))
        else:
            return await previous(request)
        await peer.response(
            ReadPropertyACK(
                context=request,
                objectIdentifier=request.objectIdentifier,
                propertyIdentifier=request.propertyIdentifier,
                propertyValue=Any(value),
            )
        )

    peer.do_ReadPropertyRequest = read
    before = list(mutations(peer))
    options = recovery.Review(**target, receipt_id=rid, operation_id="review-disabled-fx")
    denied = await service.reconcile(receipt_id=rid, operation_id="reject-enabled-fx")
    assert denied["latest_readback"]["application_start"]["status"] == "unconfirmed"
    with pytest.raises(ValueError):
        await recovery.review(service, options)
    enabled = False
    mark = await service.reconcile(receipt_id=rid, operation_id="inspect-disabled-fx")
    proof = mark["latest_readback"]["application_start"]
    assert proof["retained_disabled_fx"] and proof["compared_bytes"] == len(trial)
    plan = await recovery.review(service, options)
    enabled = True
    with pytest.raises(ValueError):
        await recovery.apply(service, action(plan))
    assert list(mutations(peer)) == before
    enabled = False
    peer.mode = ""
    previous_init = peer.do_ReinitializeDeviceRequest

    async def restart(request):
        await previous_init(request)
        if str(request.reinitializedStateOfDevice) == "end-restore" and peer.files[3] == original:
            peer.metadata["system-status"] = 0

    peer.do_ReinitializeDeviceRequest = restart
    plan = await recovery.review(service, options)
    done = await recovery.apply(service, action(plan))
    assert not done["pending"] and done["latest_readback"]["status"] == "recovered_original"
    assert peer.files[3] == original
    assert service.storage.load(req.capture_id)[1][3] != trial
