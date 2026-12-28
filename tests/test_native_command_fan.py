"""Zone-state fan relay, no independent current switch. Authored controller files only."""

import struct
from functools import partial

import pytest
from bacpypes3.basetypes import PriorityArray, PriorityValue
from bacpypes3.primitivedata import Boolean
from bms_tool import native_elapsed_checkpoint as timer
from bms_tool import native_inline_grouped as group
from bms_tool import native_parallel_totals as totals
from bms_tool.moi_identity import MoiIdentity
from bms_tool.native_inputs import archive, encoded, replace_properties
from bms_tool.native_snapshot_restore import merged

from . import test_native_parallel_occupancy_history as occupancy
from . import test_native_parallel_totals as counters
from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_elapsed_checkpoint import confirm
from .test_native_heat_proof import no_contact
from .test_native_measured_elapsed import missing_seconds
from .test_native_parallel_occupancy_history import slot, with_occupancy
from .test_native_parallel_zone import zone_source
from .test_native_reheat_60_pilot import connect_valve


def backup():
    data = no_contact(model="FX-PCV1630-0")
    app = MoiIdentity(data[3])
    # Expose the same live root input as the protocol peer.
    data[3] = archive(
        app,
        [
            replace_properties(app, r, {3807: encoded(Boolean(True)), 2567: encoded(Boolean(True))})
            if app.reader.scalar(r, 2390) == "HTG-EN"
            else app.data[r["offset"] : r["end_offset"]]
            for r in app.records
        ],
    )
    for pid, n in ((15, 12), (33, 470)):
        data[11] += struct.pack(">HIHBBHHH", 16, 4 << 22 | 813, pid, 0x6F, 2, 239, len(data[12]), 0)
        data[12] += slot(n)
    return data


def source():
    files = with_occupancy(backup())
    app = MoiIdentity(files[3])
    identity = {
        "model-name": app.summary()["model"],
        "object-name": app.summary()["name"],
        "device": f"device,{app.instance}",
        "firmware-revision": "6.2.0.1054",
        "vendor-identifier": 5,
    }
    return files, identity


@pytest.fixture(params=["6.2.0.1054", "6.2.2.6"])
def release(request, monkeypatch):
    original = counters.target_with_counter
    monkeypatch.setattr(counters, "target_with_counter", partial(original, release=request.param))
    return request.param


def test_requires_explicit_command_and_rejects_real_contact(release):
    files, identity = source()
    identity["firmware-revision"] = release
    points, saved, _ = totals.retained(files, identity, include_occupancy=True, command_only=True)
    assert points == {"fan_command": "binary-output,813", "temporary_occupancy": "binary-value,974"}
    assert saved["fan_command"] == dict(changes=12, seconds=470)
    for other, who, occ, cmd in [
        (files, identity, True, False),
        (files, identity, False, True),
        (files, {**identity, "firmware-revision": "6.0.0.0165"}, True, True),
        (files, {**identity, "firmware-revision": "6.2.2.7"}, True, True),
        (files, {**identity, "vendor-identifier": 18}, True, True),
        (with_occupancy(zone_source(model="FX-PCV1630-0")), identity, True, True),
    ]:
        with pytest.raises(ValueError):
            totals.retained(other, who, include_occupancy=occ, command_only=cmd)
    _, status = totals.compare(points, saved, [saved, saved])
    assert status == "matched"
    altered = {**saved, "fan_command": dict(changes=14, seconds=480)}
    assert totals.compare(points, saved, [saved, altered])[1] == "unstable"
    assert totals.compare(points, saved, [altered, altered])[1] == "diverged"


@pytest.mark.asyncio
@pytest.mark.parametrize("activate", [False, True])
async def test_retain_install_verify_and_return(native_link, monkeypatch, activate, release):
    peer, _, _, service, _ = native_link
    req, plan, image, _ = await prepare(native_link, monkeypatch)
    before = dict(peer.files)
    assert plan["identity"]["firmware-revision"] == release
    graph = plan["compilation"]
    assert (
        not graph["controls_outputs"]
        and graph["heat_proof"] == "fan-command"
        and "fan_status" not in graph["points"]
    )
    assert graph["fan_history"]["measurement"]["physical_proof_verified"] is False
    actual = await occupancy.group.install(service, plan, True)
    assert actual["result"]["status"] == "verified", actual["result"]
    assert actual["result"]["fan_history_readback"]["matched"]
    assert peer.files[3] == image == group.reconstruct(service, actual["intent"])
    if activate:
        actual = await connect_valve(native_link, monkeypatch, req, actual)
        assert actual["intent"]["compilation"]["heat_proof"] == "fan-command"
    original = merged(before)[0]
    peer.decode_image(original)
    candidate = await occupancy.paired.return_plan(service, req, actual)
    returned = await occupancy.paired.apply_return(service, candidate)
    assert returned["result"]["status"] == "verified", returned["result"]
    assert returned["result"]["fan_history_readback"]["matched"]
    assert peer.files[3] == original
    assert service.storage.load(req.capture_id)[1] == before


async def prepare(native_link, monkeypatch):
    peer, _, _, service, _ = native_link
    peer.command_only = True
    monkeypatch.setattr(counters, "files", lambda omit, model: backup())
    return await occupancy.exercise(
        native_link,
        monkeypatch,
        combined=True,
        unchanged=True,
        interlock={"heat_proof": "fan-command", "zone_state": True, "low_gain": True},
    )


@pytest.mark.asyncio
async def test_supported_firmware_change_still_invalidates_review(
    native_link, monkeypatch, release
):
    peer, _, _, service, _ = native_link
    _, plan, _, _ = await prepare(native_link, monkeypatch)
    assert plan["identity"]["firmware-revision"] == release
    old = dict(peer.files)
    peer.metadata["firmware-revision"] = "6.2.2.6" if release == "6.2.0.1054" else "6.2.0.1054"
    before = len(peer.events)
    outcome = await occupancy.group.install(service, plan, True)
    assert outcome["result"]["status"] == "not_sent" and not outcome["pending"]
    assert not outcome["result"]["may_have_applied"]
    assert peer.files == old and ("state", "start-restore") not in peer.events[before:]


@pytest.mark.asyncio
async def test_relay_off_at_higher_priority_prevents_installation(
    native_link, monkeypatch, release
):
    peer, _, _, service, _ = native_link
    _, plan, _, _ = await prepare(native_link, monkeypatch)
    assert plan["identity"]["firmware-revision"] == release
    old = dict(peer.files)
    slots = [PriorityValue(null=()) for _ in range(15)] + [PriorityValue(enumerated=0)]
    slots[7] = PriorityValue(enumerated=0)
    peer.changes = {(4, 87): PriorityArray(slots)}
    before = len(peer.events)
    outcome = await occupancy.group.install(service, plan, True)
    assert not outcome["pending"] and outcome["result"]["status"] == "not_sent"
    assert not outcome["result"]["may_have_applied"]
    assert peer.files == old
    assert ("state", "start-restore") not in peer.events[before:]


@pytest.mark.asyncio
@pytest.mark.parametrize("activate", [False, True])
async def test_retain_saved_occupancy_seconds(native_link, monkeypatch, activate, release):
    peer, _, _, service, target = native_link
    req, plan, _, _ = await prepare(native_link, monkeypatch)
    if activate:
        observation = await occupancy.group.install(service, plan, True)
        assert observation["result"]["status"] == "verified"
    sent = missing_seconds(peer, released=False, changes=6, seconds=223)

    async def recover(applied):
        assert applied["pending"] and applied["result"]["counter_readback"]["saved_seconds"] == 0
        rid = applied["intent"]["id"]
        again = await service.reconcile(receipt_id=rid, operation_id="confirm-missing-duration")
        assert (
            again["pending"] and again["latest_readback"]["counter_readback"]["saved_seconds"] == 0
        )
        args = timer.InstalledReview(
            **target,
            operation_id="review-zone-elapsed",
            receipt_id=rid,
            expected_firmware=release,
            verify_inactive_priority_16=True,
        )
        before = dict(peer.files)
        review = await timer.review(service, args)
        assert (
            review["counter"]["seconds"] == 223
            and review["history"]["change_count"] == 6
            and not sent
        )
        final = await timer.apply(service, confirm(review), installed=True)
        assert final["latest_readback"]["status"] == "verified" and not final["pending"]
        assert final["latest_readback"]["fan_history_readback"]["matched"]
        assert peer.files == {**before, 12: before[12][:-5] + slot(223)}
        assert sent == [("binary-value,974", 33, None, None, 223)]
        return final

    if activate:
        await connect_valve(native_link, monkeypatch, req, observation, recover=recover)
    else:
        await recover(await occupancy.group.install(service, plan, True))


@pytest.mark.asyncio
async def test_grouped_fx_network_fallback_requires_a_proven_unoccupied_path():
    from . import test_native_inline_local_occupancy as occupancy_inputs

    points, attrs, native, identity, request = occupancy_inputs.peer()
    request.window_probe = "off"
    request.parallel_fan = True
    identity.update(
        {"vendor-identifier": 5, "model-name": "FX-PCV1630-0", "firmware-revision": "6.2.2.6"}
    )
    files = occupancy_inputs.drawing()

    async def review():
        return await group.guard_network_commands(
            native, None, identity, files, occupancy_inputs.ROOT, request
        )

    actual = await review()
    assert actual["status"] == "present"
    assert actual["effective"] == actual["local_default"] == "Unoccupied"
    for key, value in [
        ("vendor-identifier", 18),
        ("model-name", "MS-VMA1630-0"),
        ("firmware-revision", "6.2.2.7"),
    ]:
        old = identity[key]
        identity[key] = value
        with pytest.raises(ValueError):
            await review()
        identity[key] = old
    request.auto_reissue_object = occupancy_inputs.MODE
    with pytest.raises(ValueError):
        await review()
    request.auto_reissue_object = None
    request.parallel_fan = False
    with pytest.raises(ValueError):
        await review()
    request.parallel_fan = True
    with pytest.raises(ValueError):
        await occupancy_inputs.guard_network_commands(
            native, None, identity, files, occupancy_inputs.ROOT, request
        )
    attrs[3111] = 0
    with pytest.raises(ValueError):
        await review()
    attrs[3111] = 1
    points[occupancy_inputs.OUT]["present-value"] = 1
    with pytest.raises(ValueError):
        await review()
