"""Authored UDP peer, including a real interrupted stream and post-timeout partial File."""

import pytest
from bacpypes3.apdu import ReadPropertyACK
from bacpypes3.constructeddata import Any
from bacpypes3.primitivedata import Unsigned
from bms_tool import native_interrupted_restore as recovery
from bms_tool.native_snapshot_restore import reconstruct_intent

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_default_transfer import mutations
from .test_native_order_recovery_transfer import selected_target
from .test_native_snapshot_restore import apply_request, prepared


async def partial(link, target, *, lost_reply=False, plan=None, drop_on_wire=False):
    peer, _, _, native, _ = link
    if plan is None:
        _, _, plan = await prepared(
            link, target, compressed=False, desired_modules=38, current_modules=41
        )
    send = peer.do_AtomicWriteFileRequest
    state = peer.do_ReinitializeDeviceRequest
    read = peer.do_ReadPropertyRequest

    async def interrupt(req):
        if req.accessMethod.streamAccess.fileStartPosition:
            if drop_on_wire:
                # Complete the device transaction, losing the reply downstream.
                # A permanently open server transaction instead absorbs a later
                # request with the same invoke ID on a long verification run.
                transmit = peer.asap.request
                dropped = []

                async def drop(packet):
                    if packet.apduInvokeID == req.apduInvokeID and packet.apduService == 7:
                        dropped.append(packet)
                        return
                    await transmit(packet)

                peer.asap.request = drop
                try:
                    await send(req)
                finally:
                    peer.asap.request = transmit
                assert len(dropped) == 1
                return
            if lost_reply:
                peer.mode = "drop-block"
                await send(req)
            return
        await send(req)

    peer.do_AtomicWriteFileRequest = interrupt
    result = await native.apply_snapshot_restore(**apply_request(plan))
    assert result["pending"] and result["events"][-1]["stage"] == "dispatch-application-block"
    assert len(peer.stage) > 0
    peer.mode = "normal"
    peer.restore = False
    peer.do_AtomicWriteFileRequest = send
    peer.files[3] = bytes(peer.stage)
    peer.metadata["system-status"] = 2

    async def status(req):
        if str(req.propertyIdentifier) == "file-size":
            await peer.response(
                ReadPropertyACK(
                    context=req,
                    objectIdentifier=req.objectIdentifier,
                    propertyIdentifier=req.propertyIdentifier,
                    propertyValue=Any(Unsigned(len(peer.files[3]))),
                )
            )
            return
        await read(req)

    async def complete(req):
        if str(req.reinitializedStateOfDevice) == "end-restore":
            peer.metadata["system-status"] = 0
        await state(req)

    peer.do_ReadPropertyRequest = status
    peer.do_ReinitializeDeviceRequest = complete
    options = recovery.Review(
        **target, receipt_id=result["intent"]["id"], operation_id="review-interrupted"
    )
    return options, result


def request(plan):
    return recovery.Apply(
        operation_id="recover-interrupted",
        review_sha256=plan["review_sha256"],
        token=plan["token"],
        identical_restart_confirmed=True,
        application_transfer_confirmed=True,
    )


@pytest.mark.parametrize("routed,lost_reply", [(False, True), (True, False)])
async def test_complete_from_zero_and_retain_unknown_outcome(native_link, routed, lost_reply):
    peer, _, _, native, _ = native_link
    async with selected_target(native_link, routed) as target:
        options, before = await partial(native_link, target, lost_reply=lost_reply)
        prior = list(mutations(peer))
        expected = reconstruct_intent(native.storage, before["intent"])
        plan = await recovery.review(native, options)
        assert mutations(peer) == prior and plan["partial_bytes"] == len(peer.files[3])
        assert plan["restart_at"] == 0
        receipt = await recovery.apply(native, request(plan))
        assert not receipt["pending"], receipt["events"][-1]
        assert receipt["result"] == before["result"]
        assert receipt["latest_readback"]["status"] == "verified"
        assert peer.files[3] == expected
        assert mutations(peer).count(("state", "start-restore")) == 2
        assert mutations(peer).count(("state", "end-restore")) == 1
        with pytest.raises(ValueError, match="fresh identical"):
            await recovery.apply(native, request(plan))


@pytest.mark.parametrize("fault", ["wrong-byte", "in-progress", "identity", "size", "consumed"])
async def test_change_after_review_never_writes(native_link, fault):
    peer, _, _, native, target = native_link
    options, _ = await partial(native_link, target)
    before = list(mutations(peer))
    plan = await recovery.review(native, options)
    if fault == "wrong-byte":
        data = peer.files[3]
        peer.files[3] = bytes([data[0] ^ 1]) + data[1:]
    elif fault == "in-progress":
        peer.metadata["system-status"] = 3
    elif fault == "identity":
        peer.metadata["firmware-revision"] = "replacement"
    elif fault == "size":
        peer.files[3] = peer.files[3][:-1]
    else:
        native.storage.event(
            options.receipt_id,
            "interrupted-recovery-intent",
            {"last_event_sha256": plan["last_event_sha256"]},
        )
    with pytest.raises(ValueError):
        await recovery.apply(native, request(plan))
    assert mutations(peer) == before
    assert native.storage.receipt(options.receipt_id)["pending"]


async def test_event_racing_final_reservation_prevents_any_transfer(native_link, monkeypatch):
    peer, _, _, native, target = native_link
    options, _ = await partial(native_link, target)
    before = list(mutations(peer))
    plan = await recovery.review(native, options)
    append = native.storage.event

    def race(rid, stage, detail):
        if stage == "interrupted-recovery-intent":
            append(rid, "readback", {"status": "unknown"})
        return append(rid, stage, detail)

    monkeypatch.setattr(native.storage, "event", race)
    with pytest.raises(ValueError, match="changed"):
        await recovery.apply(native, request(plan))
    assert mutations(peer) == before


async def test_loss_during_recovery_keeps_lock_without_another_dispatch(native_link):
    peer, _, _, native, target = native_link
    options, initial = await partial(native_link, target)
    plan = await recovery.review(native, options)
    peer.mode = "drop-block"
    answer = await recovery.apply(native, request(plan))
    assert answer["pending"] and answer["result"] == initial["result"]
    assert answer["events"][-1]["stage"] == "interrupted-incomplete"
    with pytest.raises(ValueError, match="interrupted"):
        await recovery.review(native, options)
    assert mutations(peer).count(("state", "start-restore")) == 2
    assert ("state", "end-restore") not in mutations(peer)


async def test_replaced_local_application_prevents_recovery(native_link):
    peer, _, _, native, target = native_link
    options, result = await partial(native_link, target)
    plan = await recovery.review(native, options)
    folder = native.storage.capture_folder(result["intent"]["backup_id"])
    payload = folder / "reviewed-application.bin"
    payload.write_bytes(payload.read_bytes()[:-1])
    before = list(mutations(peer))
    with pytest.raises(ValueError, match="retained payload"):
        await recovery.apply(native, request(plan))
    assert mutations(peer) == before


async def test_stale_or_missing_confirmation_cannot_apply(native_link):
    peer, _, _, native, target = native_link
    options, _ = await partial(native_link, target)
    plan = await recovery.review(native, options)
    before = list(mutations(peer))
    with pytest.raises(ValueError, match="fresh identical"):
        await recovery.apply(
            native, request(plan).model_copy(update={"identical_restart_confirmed": False})
        )
    with pytest.raises(ValueError, match="fresh identical"):
        await recovery.apply(native, request(plan))
    plan = await recovery.review(native, options)
    native.plans[plan["token"]]["expires"] = 0
    with pytest.raises(ValueError, match="expired"):
        await recovery.apply(native, request(plan))
    assert mutations(peer) == before


async def test_conflicting_activity_after_review_keeps_original_lock(native_link, monkeypatch):
    peer, _, _, native, target = native_link
    options, _ = await partial(native_link, target)
    plan = await recovery.review(native, options)
    before = list(mutations(peer))

    def active(*, returning_monitor):
        assert returning_monitor == options.receipt_id
        raise ValueError("Stop polling")

    monkeypatch.setattr(native.instances, "activity_guard", active)
    with pytest.raises(ValueError, match="Stop polling"):
        await recovery.apply(native, request(plan))
    assert mutations(peer) == before and native.storage.receipt(options.receipt_id)["pending"]
