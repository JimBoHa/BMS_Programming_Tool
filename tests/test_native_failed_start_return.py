"""Exercise recovery with independent authored controller state and UDP transfers."""

import pytest
from bms_tool import native_failed_start_return as restore
from bms_tool.moi_identity import MoiIdentity, sha

from .test_native_application_start_failure import failed_station
from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_default_transfer import mutations
from .test_native_order_recovery_transfer import selected_target


async def prepare(link, target):
    peer, _, _, native, _ = link
    parent, original, candidate, _ = await failed_station(link, "complete", target)
    result = await native.reconcile(receipt_id=parent["id"], operation_id="inspect-failed-start")
    details = result["latest_readback"]["application_start"]
    assert details["status"] == "image_present_application_not_running"
    assert details["image_sha256"] == sha(candidate)
    options = restore.Review(**target, receipt_id=parent["id"], operation_id="review-failed-start")
    image, _ = native.restore_source(
        {
            "restore_capture_id": original["id"],
            "restore_snapshot_sha256": original["evidence_sha256"],
        }
    )
    prior = peer.do_ReinitializeDeviceRequest

    async def start_original(req):
        await prior(req)
        if str(req.reinitializedStateOfDevice) == "end-restore" and peer.files[3] == image:
            peer.metadata["system-status"] = 0
            peer.metadata["application-software-version"] = original["identity"][
                "application-software-version"
            ]

    peer.do_ReinitializeDeviceRequest = start_original
    return options, result, image


def action(plan):
    return restore.Apply(
        token=plan["token"],
        review_sha256=plan["review_sha256"],
        operation_id="recover-failed-image",
        application_transfer_confirmed=True,
        original_return_confirmed=True,
    )


@pytest.mark.parametrize("routed", [False, True])
async def test_only_acknowledged_nonstarting_image_returns_once(native_link, routed):
    peer, _, _, native, _ = native_link
    async with selected_target(native_link, routed) as target:
        options, first, image = await prepare(native_link, target)
        before = list(mutations(peer))
        plan = await restore.review(native, options)
        assert plan["payload_sha256"] == sha(image)
        assert plan["native_payload_sha256"] == sha(MoiIdentity(image).data)
        assert plan["failed_start"] == first["latest_readback"]["application_start"]
        assert mutations(peer) == before
        result = await restore.apply(native, action(plan))
        assert not result["pending"], result["events"][-1]
        assert result["result"] == first["result"]
        current = result["latest_readback"]
        assert current["status"] == "recovered_original"
        assert current["operational"] and not current["proposed_change_verified"]
        assert peer.files[3] == image
        assert current["native_sha256"] == plan["native_payload_sha256"]
        assert mutations(peer).count(("state", "start-restore")) == 1
        assert mutations(peer).count(("state", "end-restore")) == 1
        with pytest.raises(ValueError):
            await restore.apply(native, action(plan))
        with pytest.raises(ValueError):
            await restore.review(native, options)


@pytest.mark.parametrize("change", ["prefix", "version", "online", "id", "review", "readback"])
async def test_changed_recovery_evidence_prevents_restore(native_link, change):
    peer, _, _, native, target = native_link
    options, prior, _ = await prepare(native_link, target)
    plan = await restore.review(native, options)
    before = list(mutations(peer))
    if change == "prefix":
        image = peer.files[3]
        peer.files[3] = bytes([image[0] ^ 1]) + image[1:]
    elif change == "version":
        peer.metadata["firmware-revision"] = "replacement"
    elif change == "online":
        peer.metadata["system-status"] = 0
    elif change == "id":
        peer.instance = 2
    elif change == "review":
        native.plans[plan["token"]]["expires"] = 0
    else:
        native.storage.event(options.receipt_id, "readback", {"status": "unknown"})
    with pytest.raises(ValueError):
        await restore.apply(native, action(plan))
    assert mutations(peer) == before and native.storage.receipt(options.receipt_id)["pending"]
    assert native.storage.receipt(options.receipt_id)["result"] == prior["result"]


async def test_unknown_return_never_replays(native_link):
    peer, _, _, native, target = native_link
    options, _, _ = await prepare(native_link, target)
    plan = await restore.review(native, options)
    peer.mode = "drop-block"
    result = await restore.apply(native, action(plan))
    assert result["pending"] and result["events"][-1]["stage"] == "failed-start-return-incomplete"
    with pytest.raises(ValueError):
        await restore.review(native, options)
    assert mutations(peer).count(("state", "start-restore")) == 1
    assert ("state", "end-restore") not in mutations(peer)


@pytest.mark.parametrize("scenario", ["recover", "bad-byte", "running", "receipt-change"])
async def test_interrupted_monitor_returns_original_only(native_link, scenario):
    from bacpypes3.apdu import ReadPropertyACK
    from bacpypes3.constructeddata import Any
    from bacpypes3.primitivedata import Unsigned
    from bms_tool.native_inline_monitor_transfer import MonitorApply, MonitorReview, review

    from .test_native_inline_monitor import observation_peer

    peer, _, _, native, target = native_link
    observation_peer(peer, "")
    cap = await native.capture(**target, operation_id="capture-initial")
    plan = await review(
        native,
        MonitorReview(
            **target,
            operation_id="review-sampling",
            capture_id=cap["id"],
            snapshot_sha256=cap["snapshot_evidence_sha256"],
            first_instance=100,
        ),
    )
    write = peer.do_AtomicWriteFileRequest

    async def lost_second(req):
        if req.accessMethod.streamAccess.fileStartPosition:
            return
        await write(req)

    peer.do_AtomicWriteFileRequest = lost_second
    initial = await native.apply_reviewed(
        MonitorApply(
            operation_id="trial-clock",
            token=plan["token"],
            review_sha256=plan["review_sha256"],
            monitor_confirmed=True,
            application_transfer_confirmed=True,
        ),
        default_edit=False,
        inline_kind="inline-monitor",
    )
    assert initial["pending"] and initial["events"][-1]["stage"] == "dispatch-application-block"
    peer.files[3] = bytes(peer.stage)
    assert peer.files[3]
    peer.restore = False
    peer.do_AtomicWriteFileRequest = write
    peer.metadata["system-status"] = 2
    read = peer.do_ReadPropertyRequest
    restart = peer.do_ReinitializeDeviceRequest

    async def state(req):
        if str(req.reinitializedStateOfDevice) == "end-restore":
            peer.metadata["system-status"] = 0
        await restart(req)

    async def read_size(req):
        if str(req.propertyIdentifier) == "file-size":
            return await peer.response(
                ReadPropertyACK(
                    context=req,
                    objectIdentifier=req.objectIdentifier,
                    propertyIdentifier=req.propertyIdentifier,
                    propertyValue=Any(Unsigned(len(peer.files[3]))),
                )
            )
        await read(req)

    peer.do_ReinitializeDeviceRequest = state
    peer.do_ReadPropertyRequest = read_size
    options = restore.Review(
        **target, operation_id="review-return", receipt_id=initial["intent"]["id"]
    )
    before = list(mutations(peer))
    recovery = await restore.review(native, options)
    assert recovery["failed_start"]["status"] == "interrupted_inline_prefix"
    assert recovery["failed_start"]["prefix_sha256"] == sha(peer.files[3])
    assert recovery["payload_sha256"] != initial["intent"]["payload_sha256"]
    if scenario == "recover":
        returned = await restore.apply(native, action(recovery))
        assert not returned["pending"], returned["events"][-1]
        assert returned["latest_readback"]["status"] == "recovered_original"
        assert returned["result"] == initial["result"]
        assert sha(peer.files[3]) == recovery["payload_sha256"]
        assert mutations(peer).count(("state", "start-restore")) == 2
        assert mutations(peer).count(("state", "end-restore")) == 1
        return
    if scenario == "bad-byte":
        data = peer.files[3]
        peer.files[3] = data[:-1] + bytes([data[-1] ^ 1])
    elif scenario == "running":
        peer.metadata["system-status"] = 0
    else:
        native.storage.event(options.receipt_id, "readback", {"status": "unknown"})
    with pytest.raises(ValueError):
        await restore.apply(native, action(recovery))
    assert mutations(peer) == before and native.storage.receipt(options.receipt_id)["pending"]
