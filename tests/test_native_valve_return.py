"""A returned calculation remains a calculation. No transfer is ever retried automatically."""

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from bacpypes3.apdu import ReadPropertyACK
from bacpypes3.basetypes import DateTime, TimeStamp
from bacpypes3.constructeddata import Any
from bacpypes3.primitivedata import Date, Time, Unsigned
from bms_tool import native_elapsed_checkpoint as timer
from bms_tool import native_empty_valve_start as empty_start
from bms_tool import native_failed_start_return as restore
from bms_tool import native_inline_grouped_valve as valve
from bms_tool import native_valve_return as returned
from bms_tool.moi_identity import MoiIdentity, seal, sha
from pydantic import ValidationError

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_default_transfer import mutations
from .test_native_elapsed_checkpoint import confirm
from .test_native_failed_start_return import action
from .test_native_inline_grouped import FIRST, capture
from .test_native_inline_grouped_readback import check_receipt
from .test_native_measured_elapsed import missing_seconds
from .test_native_parallel_occupancy_history import exercise, group


def accept(plan):
    return valve.ValveApply(
        operation_id="connect-after-review",
        token=plan["token"],
        review_sha256=plan["review_sha256"],
        valve_connection_confirmed=True,
        application_transfer_confirmed=True,
        fan_history_confirmed=True,
    )


async def test_journal_reserves_one_verified_empty_start(native_link):
    _, _, _, native, target = native_link
    storage = native.storage
    rid = "a" * 32
    body = dict(
        id=rid,
        identity={"device": target["device"]},
        change_kind=valve.KIND,
        valve_connection_confirmed=True,
        application_transfer_confirmed=True,
        compilation=dict(
            observation={"last_restore_time": "original"}, parallel_fan=True, controls_outputs=True
        ),
        payload_sha256=sha(b"attempt"),
        backup_id="b" * 32,
        target=native.target(restore.Review(**target, receipt_id=rid, operation_id="empty-review")),
    )
    intent = storage.intent(body)
    start = storage.event(rid, "dispatch-start-restore", dict(service=20, invoke_id=1))
    storage.finish(
        rid,
        dict(
            status="unknown",
            may_have_applied=True,
            protocol_accepted=False,
            intent_sha256=intent["evidence_sha256"],
        ),
    )
    evidence = empty_start.evidence(
        intent, [start], {"request": {"restore_snapshot_sha256": sha(b"backup")}}, b"original"
    )
    detail = dict(
        failed_start=evidence,
        intent_sha256=intent["evidence_sha256"],
        receipt_id=rid,
        target=intent["target"],
        identity=intent["identity"],
        original_capture_id=intent["backup_id"],
        original_return_confirmed=True,
        application_transfer_confirmed=True,
        last_event_sha256=seal(start),
        payload_sha256=sha(b"original"),
    )
    for key, value in (
        ("last_event_sha256", "wrong"),
        ("original_return_confirmed", False),
        ("payload_sha256", "wrong"),
        ("failed_start", {**evidence, "file_dispatches": 1}),
    ):
        with pytest.raises(ValueError):
            storage.event(rid, restore.INTERRUPTED, {**detail, key: value})
    marker = storage.event(rid, restore.INTERRUPTED, detail)
    assert storage.receipt(rid)["events"] == [start, marker]
    with pytest.raises(ValueError):
        storage.event(rid, restore.INTERRUPTED, detail)


@pytest.mark.parametrize(
    "case",
    [
        "exact",
        "running",
        "busy",
        "length",
        "stamp",
        "identity",
        "extra",
        "ack",
        "service",
        "invoke",
        "different",
        "missing-time",
        "other",
        "unconfirmed",
    ],
)
async def test_empty_start_is_bound_to_original_inactive_station(case):
    target = {"device": "device,100"}
    intent = dict(
        id="one",
        identity=target,
        change_kind="inline-grouped-valve",
        valve_connection_confirmed=True,
        application_transfer_confirmed=True,
        compilation=dict(
            observation={"last_restore_time": "original"}, parallel_fan=True, controls_outputs=True
        ),
    )
    events = [
        dict(receipt_id="one", stage="dispatch-start-restore", detail=dict(service=20, invoke_id=1))
    ]
    if case == "extra":
        events.append(deepcopy(events[0]))
    if case == "ack":
        events[0]["stage"] = "ack-start-restore"
    if case == "service":
        events[0]["detail"]["service"] = 7
    if case == "invoke":
        events[0]["detail"]["invoke_id"] = -1
    if case == "different":
        events[0]["receipt_id"] = "other"
    if case == "missing-time":
        intent["compilation"]["observation"].clear()
    if case == "other":
        intent["change_kind"] = "inline-grouped"
    if case == "unconfirmed":
        intent["valve_connection_confirmed"] = False
    station = {"device": "device,101"} if case == "identity" else target
    readings = [
        {"running": 0, "busy": 5}.get(case, 2),
        "later" if case == "stamp" else "original",
        int(case == "length"),
    ]
    path = SimpleNamespace(_guard=Mock(), _read=AsyncMock(side_effect=readings))
    native = SimpleNamespace(
        path=path, instances=SimpleNamespace(_identity=AsyncMock(return_value=station))
    )
    if case == "exact":
        await empty_start.verify(native, {}, intent, events)
        assert path._guard.call_count == 2
        assert [c.args[1:] for c in path._read.await_args_list] == [
            ("device,100", "system-status"),
            ("device,100", "last-restore-time"),
            ("file,3", "file-size"),
        ]
    else:
        with pytest.raises(ValueError):
            await empty_start.verify(native, {}, intent, events)


async def interrupted(link, monkeypatch, *, timer_loss=True, interrupt_return=False, empty=False):
    peer, _, _, native, target = link
    source, first_plan, _, _ = await exercise(link, monkeypatch)
    trial = await group.install(native, first_plan, True)
    assert trial["result"]["status"] == "verified"
    graph = trial["intent"]["compilation"]
    peer.grouped_settings = {x["object"]: name for name, x in graph["new_avs"].items()}
    previous = dict(peer.files)
    _, review = valve.draft.from_captures(
        native,
        valve.draft.RetainedDraft(
            **target,
            capture_id=source.capture_id,
            snapshot_sha256=source.snapshot_sha256,
            operation_id="prepare-control-drawing",
            parallel_fan=True,
            first_instance=FIRST,
            prototype_source="built-in",
            layout="ordered-activities",
            sampling="alternating-pulses",
            purpose="control",
            include_identifier_counts=True,
        ),
    )
    backup = await capture(native, target, "capture-working-calculation")
    write = peer.do_AtomicWriteFileRequest
    outcomes = []

    async def lost_second(req):
        if req.accessMethod.streamAccess.fileStartPosition == 0:
            await write(req)

    async def connect_once(proof, tick):
        peer.budget[1292] = len(MoiIdentity(previous[3]).records) + 31
        opts = valve.ValveReview(
            **target,
            **backup,
            operation_id="review-one-connection",
            observation_receipt_id=trial["intent"]["id"],
            observation_sha256=proof["evidence_sha256"],
            control_draft_sha256=review["review_sha256"],
            parallel_fan=True,
        )
        plan = await valve.review(native, opts)
        peer.do_AtomicWriteFileRequest = lost_second
        previous_mode = peer.mode
        if empty:
            peer.mode = "drop-start"
        initial = await native.apply_reviewed(
            accept(plan), default_edit=False, inline_kind=valve.KIND
        )
        peer.mode = previous_mode
        assert initial["pending"]
        if empty:
            assert [e["stage"] for e in initial["events"]] == ["dispatch-start-restore"]
        else:
            assert initial["events"][-1]["stage"] == "dispatch-application-block"
        outcomes.append((initial, opts))

    await check_receipt(peer, native, target, monkeypatch, trial, after_proof=connect_once)
    ((initial, opts),) = outcomes
    peer.files[3] = bytes(peer.stage)
    assert bool(peer.files[3]) is (not empty)
    peer.restore = False
    peer.do_AtomicWriteFileRequest = write
    peer.metadata["system-status"] = 2
    read = peer.do_ReadPropertyRequest
    restart = peer.do_ReinitializeDeviceRequest

    async def state(req):
        if str(req.reinitializedStateOfDevice) == "end-restore":
            peer.metadata["system-status"] = 0
        await restart(req)

    async def size(req):
        if empty and str(req.propertyIdentifier) == "last-restore-time":
            # The observation peer exits its temporary property handler before
            # recovery. The same authored controller still has that timestamp.
            stamp = TimeStamp(dateTime=DateTime(date=Date("2020-01-03"), time=Time("03:04:05")))
            return await peer.response(
                ReadPropertyACK(
                    context=req,
                    objectIdentifier=req.objectIdentifier,
                    propertyIdentifier=req.propertyIdentifier,
                    propertyValue=Any(stamp),
                )
            )
        if empty and int(req.propertyIdentifier) == 3380:
            return await peer.response(
                ReadPropertyACK(
                    context=req,
                    objectIdentifier=req.objectIdentifier,
                    propertyIdentifier=req.propertyIdentifier,
                    propertyValue=Any(Unsigned(500000)),
                )
            )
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
    peer.do_ReadPropertyRequest = size
    sent = missing_seconds(peer, False) if timer_loss else []
    rid = initial["intent"]["id"]
    query = restore.Review(**target, operation_id="review-original-return", receipt_id=rid)
    with pytest.raises(ValueError):
        await native.reconcile(
            receipt_id=rid, operation_id="early-observation", recover_missing_file_reply=True
        )
    if empty:
        before = list(mutations(peer))
        peer.files[3] = b"x"
        with pytest.raises(ValueError, match="empty File"):
            await restore.review(native, query)
        peer.files[3] = b""
        assert list(mutations(peer)) == before
    recovery = await restore.review(native, query)
    if empty:
        assert recovery["failed_start"]["file_dispatches"] == 0
        assert recovery["failed_start"]["status"] == "empty_after_unanswered_valve_start"
    else:
        assert recovery["failed_start"]["prefix_sha256"] == sha(peer.files[3])
    if interrupt_return:
        peer.do_AtomicWriteFileRequest = lost_second
    result = await restore.apply(native, action(recovery))
    if interrupt_return:
        assert (
            result["pending"] and result["events"][-1]["stage"] == "failed-start-return-incomplete"
        )
        peer.do_AtomicWriteFileRequest = write
        peer.files[3] = bytes(peer.stage)
        peer.restore = False
        peer.metadata["system-status"] = 2
        return trial, opts, result, sent
    # Scope this simulated storage failure to this particular restart.
    peer.do_ReinitializeDeviceRequest = state
    assert result["pending"] is timer_loss, result["events"][-1]
    assert result["result"] == initial["result"]
    assert sha(peer.files[3]) == recovery["payload_sha256"]
    return trial, opts, result, sent


async def test_restore_only_original_after_empty_valve_start(native_link, monkeypatch):
    _, _, _, native, _ = native_link
    _, _, record, _ = await interrupted(native_link, monkeypatch, timer_loss=False, empty=True)
    assert not record["pending"] and record["latest_readback"]["status"] == "recovered_original"
    assert record["latest_readback"]["operational"]
    payload, marker, _ = returned.original_dispatch(native, record)
    assert sha(payload) == marker["payload_sha256"]
    assert marker["failed_start"]["compared_bytes"] == 0


async def test_repair_verified_partial_original_without_repeating_valve_change(
    native_link, monkeypatch
):
    from bms_tool import native_valve_repair as repair

    peer, _, _, native, target = native_link
    _, _, first, _ = await interrupted(
        native_link, monkeypatch, timer_loss=False, interrupt_return=True
    )
    rid = first["intent"]["id"]
    query = repair.Review(
        **target,
        receipt_id=rid,
        operation_id="review-partial-original",
        expected_firmware=first["intent"]["identity"]["firmware-revision"],
    )
    before = list(mutations(peer))
    with pytest.raises(ValueError):
        await repair.review(native, query.model_copy(update={"expected_firmware": "other"}))
    plan = await repair.review(native, query)
    assert plan["partial_bytes"] == len(peer.files[3])
    assert plan["partial_sha256"] == sha(peer.files[3])
    assert plan["all_block_acks_required"] and plan["block_pause_seconds"] == 1.25

    def accept_original(review):
        return repair.Apply(**action(review).model_dump(), interrupted_return_confirmed=True)

    prefix = peer.files[3]
    peer.files[3] = b"!" + prefix[1:]
    with pytest.raises(ValueError, match="prefix"):
        await repair.apply(native, accept_original(plan))
    peer.files[3] = prefix
    assert list(mutations(peer)) == before
    peer.metadata["system-status"] = 0
    with pytest.raises(ValueError, match="Download Required"):
        await repair.review(native, query)
    peer.metadata["system-status"] = 2
    plan = await repair.review(native, query)
    assert list(mutations(peer)) == before
    monkeypatch.setattr("bms_tool.application_files.REPAIR_BLOCK_PAUSE", 0.001)
    req = accept_original(plan)
    final = await repair.apply(native, req)
    assert final["intent"] == first["intent"] and final["result"] == first["result"]
    assert not final["pending"], final["events"][-1]
    assert final["latest_readback"]["status"] == "recovered_original"
    assert final["latest_readback"]["proposed_change_verified"] is False
    assert sha(peer.files[3]) == plan["payload_sha256"]
    assert returned.journal(native, final)[0] == peer.files[3]
    blocks = [
        e["detail"]["offset"]
        for e in final["events"]
        if e["stage"] == repair.PREFIX + "dispatch-application-block"
    ]
    assert blocks == list(range(0, len(peer.files[3]), plan["chunk"]))
    after = list(mutations(peer))
    with pytest.raises(ValueError):
        await repair.apply(native, req)
    with pytest.raises(ValueError):
        await repair.review(native, query)
    assert list(mutations(peer)) == after


async def test_save_returned_timer_without_repeating_interrupted_change(native_link, monkeypatch):
    peer, _, _, native, target = native_link
    _, _, original, sent = await interrupted(native_link, monkeypatch)
    old = dict(peer.files)
    before = list(mutations(peer))
    rid = original["intent"]["id"]
    options = timer.InstalledReview(
        **target,
        receipt_id=rid,
        operation_id="inspect-saved-timer",
        verify_returned_valve=True,
        expected_firmware=original["intent"]["identity"]["firmware-revision"],
        verify_inactive_priority_16=True,
    )
    for step in (1, 2):
        with pytest.raises(ValueError, match="twice"):
            await timer.review(native, options)
        receipt = await native.reconcile(
            receipt_id=rid, operation_id=f"review-recovery-{step}", recover_missing_file_reply=True
        )
        live = receipt["latest_readback"]
        assert live["returned_image"]["proposed_change_verified"] is False
        assert live["counter_readback"]["live_seconds"] == 311
        assert live["counter_readback"]["saved_seconds"] == 0
    for option in (
        {"verify_returned_valve": False},
        {"verify_recovered_restore": True},
        {"measured_history_sha256": "0" * 64},
    ):
        with pytest.raises(ValueError):
            timer.source(native, options.model_copy(update=option))
    for label in (
        "failed-start-ack-end-restore",
        "failed-start-application-file-acknowledged",
        "failed-start-dispatch-application-block",
        restore.INTERRUPTED,
        "readback",
    ):
        broken = deepcopy(receipt)
        broken["events"].remove(next(e for e in broken["events"] if e["stage"] == label))
        with pytest.raises(ValueError):
            returned.counter_source(native, options, broken)
    assert not sent and peer.files == old
    plan = await timer.review(native, options)
    assert plan["image"] == "returned-original" and plan["verify_returned_valve"]
    after = await timer.apply(native, confirm(plan), installed=True)
    assert after["result"] == original["result"] and not after["pending"]
    proof = after["latest_readback"]
    assert proof["status"] == "recovered_original" and not proof["proposed_change_verified"]
    assert sent == [("binary-value,974", 33, None, None, 311)]
    assert peer.files[3] == old[3] and peer.files[11] == old[11]
    assert mutations(peer) == before
    with pytest.raises(ValueError):
        await timer.review(native, options)
    assert len(sent) == 1


@pytest.mark.parametrize("value", ["yes", 0, None])
def test_verify_returned_valve_requires_a_boolean(value):
    with pytest.raises(ValidationError, match="verify_returned_valve"):
        timer.InstalledReview(
            device="device,42",
            address="127.0.0.1",
            receipt_id="b" * 32,
            operation_id="verify-returned-valve",
            verify_returned_valve=value,
        )
