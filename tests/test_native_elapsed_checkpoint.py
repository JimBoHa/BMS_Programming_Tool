"""A positive exact counter checkpoint never selects a present value, time or priority."""

import asyncio
import copy
from types import MethodType

import pytest
from bacpypes3.apdu import ReadPropertyACK, SimpleAckPDU
from bacpypes3.basetypes import DateTime, PriorityArray, PriorityValue, StatusFlags
from bacpypes3.constructeddata import Any
from bacpypes3.errors import ExecutionError
from bacpypes3.primitivedata import Enumerated, Unsigned
from bms_tool import native_elapsed_checkpoint as checkpoint
from bms_tool.moi_parameters import ParameterApplication
from bms_tool.native_monitor_return import apply_return, review_return
from pydantic import ValidationError

from .test_application_preservation import add_saved_real
from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_monitor_return import approval, pending_clock
from .test_native_snapshot_restore import real_slot, with_counter


def attach(peer):
    previous = peer.do_ReadPropertyRequest
    peer.counters = []
    peer.case = "ok"

    async def read(self, req):
        pid = int(req.propertyIdentifier)
        if tuple(map(int, req.objectIdentifier)) != (5, 77) or pid not in (
            15,
            16,
            36,
            85,
            87,
            111,
            114,
            115,
        ):
            return await previous(req)
        priorities = [PriorityValue(null=()) for _ in range(16)]
        if self.case == "priority":
            priorities[14] = PriorityValue(enumerated=1)
        if self.case in ("neutral", "other", "neutral-dropped", "active-16", "wrong-type"):
            priorities[15] = PriorityValue(enumerated=int(self.case == "active-16"))
            if self.case == "other":
                priorities[11] = PriorityValue(enumerated=0)
            if self.case == "neutral-dropped" and self.counters:
                priorities[15] = PriorityValue(null=())
            if self.case == "wrong-type":
                priorities[15] = PriorityValue(unsigned=0)
        changed = self.case == "history" and self.counters
        stamp = DateTime(date=(125, 1, 6, 1), time=(12, 0, 1 if changed else 0, 0))
        value = {
            15: Unsigned(4 if self.case == "count" else 1),
            85: Enumerated(int(self.case == "active")),
            36: Enumerated(0),
            111: StatusFlags([0, 0, int(self.case == "unhealthy"), 0]),
            16: stamp,
            114: stamp,
            115: stamp,
            87: PriorityArray(priorities),
        }[pid]
        await self.response(
            ReadPropertyACK(
                context=req,
                objectIdentifier=req.objectIdentifier,
                propertyIdentifier=req.propertyIdentifier,
                propertyValue=Any(value),
            )
        )

    async def write(self, req):
        self.counters.append(
            (
                str(req.objectIdentifier),
                int(req.propertyIdentifier),
                req.propertyArrayIndex,
                req.priority,
                int(req.propertyValue.cast_out(Unsigned)),
            )
        )
        if self.case == "reject":
            raise ExecutionError(errorClass="property", errorCode="write-access-denied")
        if self.case != "unchanged":
            real_slot(self.files, -5, (7).to_bytes(4, "big"))
        if self.case != "loss":
            await self.response(SimpleAckPDU(context=req))

    peer.do_ReadPropertyRequest = MethodType(read, peer)
    peer.do_WritePropertyRequest = MethodType(write, peer)


async def setup(link, *, model="FX-PCV1630-0"):
    peer, _, _, native, target = link
    options, old, original = await pending_clock(link, model=model)
    returned = await apply_return(native, approval(await review_return(native, options)))
    query = checkpoint.CheckpointReview(
        **target, receipt_id=options.receipt_id, operation_id="checkpoint-review"
    )
    with pytest.raises(ValueError, match="twice"):
        await checkpoint.review(native, query)
    check = await native.reconcile(
        receipt_id=options.receipt_id, operation_id="fresh-counter-readback"
    )
    assert check["pending"] and returned["pending"]
    attach(peer)
    return native, peer, query


def confirm(plan):
    return checkpoint.CheckpointApply(
        operation_id="checkpoint-apply",
        token=plan["token"],
        review_sha256=plan["review_sha256"],
        same_elapsed_seconds_confirmed=True,
    )


@pytest.mark.parametrize("fault", ["ok", "reject", "loss", "unchanged", "history"])
@pytest.mark.parametrize("model", ["FX-PCV1630-0", "MS-VMA1630-0"])
async def test_checkpoint_confirmation_depends_on_actual_storage(native_link, fault, model):
    service, peer, query = await setup(native_link, model=model)
    source = copy.deepcopy(peer.files)
    plan = await checkpoint.review(service, query)
    assert not peer.counters and plan["counter"]["seconds"] == 7 and plan["saved_seconds"] == 0
    mark = len(peer.events)
    peer.case = fault
    token = confirm(plan)
    result = await checkpoint.apply(service, token)
    assert peer.counters == [("binary-value,77", 33, None, None, 7)]
    assert not any(item == ("state", "start-restore") for item in peer.events[mark:])
    assert source[3] == peer.files[3] and source[11] == peer.files[11]
    stages = [e["stage"] for e in result["events"]]
    assert stages.count(checkpoint.EVENT) == 1
    assert ("elapsed-checkpoint-ack" in stages) == (fault not in ("loss", "reject"))
    if fault in ("ok", "loss"):
        assert not result["pending"], result["events"][-1]
        assert result["latest_readback"]["status"] == "recovered_original"
    else:
        assert result["pending"]
    with pytest.raises(ValueError, match="unused"):
        await checkpoint.apply(service, token)
    with pytest.raises(ValueError):
        await checkpoint.review(service, query)
    assert len(peer.counters) == 1


@pytest.mark.parametrize("fault", ["ok", "loss", "unchanged", "reject"])
@pytest.mark.parametrize("model", ["FX-PCV1630-0", "MS-VMA1630-0"])
async def test_preserve_an_installed_clock_without_returning_it(native_link, fault, model):
    peer, _, _, service, target = native_link
    options, data, _ = await pending_clock(native_link, model=model)
    attach(peer)
    query = checkpoint.InstalledReview(
        **target, receipt_id=options.receipt_id, operation_id="verify-installed-counter"
    )
    mark = len(peer.events)
    before = peer.files.copy()
    with pytest.raises(ValueError, match="pending installation"):
        await checkpoint.review(service, query.model_copy(update={"device": "device,99"}))
    plan = await checkpoint.review(service, query)
    assert plan["image"] == "installed"
    with pytest.raises(ValueError, match="unused"):
        await checkpoint.apply(service, confirm(plan))
    assert not peer.counters
    plan = await checkpoint.review(service, query)
    peer.case = fault
    result = await checkpoint.apply(service, confirm(plan), installed=True)
    assert peer.counters == [("binary-value,77", 33, None, None, 7)]
    assert result["intent"] == data["intent"] and result["result"] == data["result"]
    assert ("state", "start-restore") not in peer.events[mark:]
    assert before[3] == peer.files[3] and before[11] == peer.files[11]
    if fault in ("ok", "loss"):
        assert not result["pending"], result["events"][-1]
        assert result["latest_readback"]["status"] == "verified"
        assert result["latest_readback"]["receipt_id"] == result["intent"]["id"]
        assert result["latest_readback"]["intent_sha256"] == result["intent"]["evidence_sha256"]
        assert (
            result["latest_readback"]["native_sha256"] == result["intent"]["native_payload_sha256"]
        )
        assert (
            result["latest_readback"]["diagnostic_execution"]["network_inputs"]["status"]
            == "present"
        )
    else:
        assert result["pending"]
    with pytest.raises(ValueError, match="pending installation"):
        await checkpoint.review(service, query)
    assert len(peer.counters) == 1


@pytest.mark.parametrize(
    "limit,enabled",
    [
        (False, True),
        (True, True),
        (None, True),
        (2.0, True),
        ("2", True),
        (0, True),
        (4, True),
        (2, False),
        (3, False),
    ],
)
def test_installed_read_budget_requires_explicit_bounded_recovery(limit, enabled):
    with pytest.raises(ValidationError) as rejected:
        checkpoint.InstalledReview(
            device="device,1",
            address="192.0.2.1",
            operation_id="read-saved-counter",
            receipt_id="c" * 32,
            recover_missing_file_reply=enabled,
            max_extra_file_reads=limit,
        )
    assert "max_extra_file_reads" in str(rejected.value) or "Enable missing file" in str(
        rejected.value
    )


@pytest.mark.parametrize(
    "mode,limit", [("distinct", 3), ("distinct", 2), ("exhausted", 2), ("same", 3), ("changed", 3)]
)
async def test_installed_checkpoint_limits_file_reads_per_backup(
    native_link, monkeypatch, mode, limit
):
    peer, _, _, service, target = native_link
    options, original, _ = await pending_clock(native_link)
    attach(peer)
    query = checkpoint.InstalledReview(
        **target,
        receipt_id=options.receipt_id,
        operation_id="several-file-replies",
        recover_missing_file_reply=True,
        max_extra_file_reads=limit,
    )
    start = len(peer.events)
    receive = peer.do_AtomicReadFileRequest
    attempts = {}

    async def lose(packet):
        cycle = peer.events[start:].count(("state", "start-backup"))
        file_id = int(packet.fileIdentifier[1])
        position = int(packet.accessMethod.streamAccess.fileStartPosition)
        missing = (11, 12, 3)[:limit] if mode == "distinct" else (11, 12, 3)
        if position == 0 and file_id in missing and mode != "changed":
            calls = attempts.setdefault((cycle, file_id), [])
            calls.append(packet.apduInvokeID)
            if len(calls) == 1 or mode == "same":
                peer.events.append(("read", file_id, position))
                return
        await receive(packet)

    monkeypatch.setattr(peer, "do_AtomicReadFileRequest", lose)
    if mode in ("same", "exhausted"):
        with pytest.raises(ValueError, match="read failed"):
            await checkpoint.review(service, query)
        assert [len(x) for x in attempts.values()] == ([2] if mode == "same" else [2, 2, 1])
        assert peer.events[start:].count(("state", "end-backup")) == 1
        assert not peer.counters and service.storage.receipt(options.receipt_id) == original
        return
    plan = await checkpoint.review(service, query)
    if mode == "changed":
        service.plans[plan["token"]]["options"].max_extra_file_reads = 2
        with pytest.raises(ValueError, match="file recovery option changed"):
            await checkpoint.apply(service, confirm(plan), installed=True)
        assert not peer.counters and service.storage.receipt(options.receipt_id) == original
        return
    result = await checkpoint.apply(service, confirm(plan), installed=True)
    assert not result["pending"] and result["latest_readback"]["status"] == "verified"
    assert peer.counters == [("binary-value,77", 33, None, None, 7)]
    assert peer.events[start:].count(("state", "end-backup")) == 3
    assert ("state", "start-restore") not in peer.events[start:]
    (intent,) = [e["detail"] for e in result["events"] if e["stage"] == checkpoint.EVENT]
    for cycle, step in enumerate((plan, intent, result["latest_readback"]), 1):
        log = step["file_read_recovery"]
        assert log["maximum_extra_reads"] == limit
        assert [r["file"] for r in log["attempts"]] == list((11, 12, 3)[:limit])
        for entry in log["attempts"]:
            calls = attempts[cycle, entry["file"]]
            assert entry["verified"] and entry["offset"] == 0
            assert calls == [entry["original_invoke_id"], entry["additional_invoke_id"]]
            assert len(set(calls)) == 2


@pytest.mark.parametrize("misses", [3, 4])
async def test_installed_counter_file_offsets_after_one_write(native_link, monkeypatch, misses):
    peer, _, _, service, target = native_link
    options, _, _ = await pending_clock(native_link)
    attach(peer)
    plan = await checkpoint.review(
        service,
        checkpoint.InstalledReview(
            **target,
            receipt_id=options.receipt_id,
            operation_id="offset-readback",
            recover_missing_file_reply=True,
            max_extra_file_reads=3,
        ),
    )
    receive = peer.do_AtomicReadFileRequest
    calls = {}

    async def lose(packet):
        offset = int(packet.accessMethod.streamAccess.fileStartPosition)
        if peer.counters and int(packet.fileIdentifier[1]) == 3:
            if offset not in calls and len(calls) < misses:
                calls[offset] = [packet.apduInvokeID]
                peer.events.append(("read", 3, offset))
                return
            if offset in calls:
                calls[offset].append(packet.apduInvokeID)
        await receive(packet)

    monkeypatch.setattr(peer, "do_AtomicReadFileRequest", lose)
    result = await checkpoint.apply(service, confirm(plan), installed=True)
    assert len(calls) == misses
    assert [len(v) for v in calls.values()] == [2, 2, 2] + ([1] if misses == 4 else [])
    observed = result["latest_readback"]
    assert result["pending"] is (misses == 4)
    assert observed["status"] == ("unknown" if misses == 4 else "verified")
    assert [a["offset"] for a in observed["file_read_recovery"]["attempts"]] == list(calls)[:3]
    with pytest.raises(ValueError, match="unused"):
        await checkpoint.apply(service, confirm(plan), installed=True)
    assert peer.counters == [("binary-value,77", 33, None, None, 7)]


@pytest.mark.parametrize("mode", ["review", "preflight", "verification", "disabled", "twice"])
async def test_installed_counter_can_recover_one_missing_read(native_link, monkeypatch, mode):
    peer, _, _, service, target = native_link
    options, original, _ = await pending_clock(native_link)
    attach(peer)
    query = checkpoint.InstalledReview(
        **target,
        receipt_id=options.receipt_id,
        operation_id="missing-counter-file-reply",
        recover_missing_file_reply=mode != "disabled",
    )
    start = len(peer.events)
    receive = peer.do_AtomicReadFileRequest
    calls = []

    async def lose(packet):
        cycle = peer.events[start:].count(("state", "start-backup"))
        sought = {"preflight": 2, "verification": 3}.get(mode, 1)
        read = packet.accessMethod.streamAccess
        if cycle == sought and int(packet.fileIdentifier[1]) == 3 and not read.fileStartPosition:
            calls.append(packet.apduInvokeID)
            if len(calls) == 1 or mode == "twice":
                peer.events.append(("read", 3, 0))
                return
        await receive(packet)

    monkeypatch.setattr(peer, "do_AtomicReadFileRequest", lose)
    if mode in ("disabled", "twice"):
        with pytest.raises(ValueError, match="File 3 read failed"):
            await checkpoint.review(service, query)
        assert len(calls) == (2 if mode == "twice" else 1)
        assert not peer.counters and service.storage.receipt(options.receipt_id) == original
        assert peer.events[start:].count(("state", "end-backup")) == 1
        return
    plan = await checkpoint.review(service, query)
    assert not peer.counters
    result = await checkpoint.apply(service, confirm(plan), installed=True)
    assert not result["pending"] and result["latest_readback"]["status"] == "verified"
    assert result["intent"] == original["intent"] and result["result"] == original["result"]
    assert peer.counters == [("binary-value,77", 33, None, None, 7)]
    assert peer.events[start:].count(("state", "end-backup")) == 3
    assert ("state", "start-restore") not in peer.events[start:]
    (intent,) = [e["detail"] for e in result["events"] if e["stage"] == checkpoint.EVENT]
    for step, body in (
        ("review", plan),
        ("preflight", intent),
        ("verification", result["latest_readback"]),
    ):
        log = body["file_read_recovery"]
        assert log["maximum_extra_reads"] == 1
        if step == mode:
            (read,) = log["attempts"]
            assert read["verified"] and read["file"] == 3 and read["offset"] == 0
            assert calls == [read["original_invoke_id"], read["additional_invoke_id"]]
            assert len(set(calls)) == 2
        else:
            assert log["attempts"] == []


@pytest.mark.parametrize("returned", [False, True])
async def test_verify_inactive_priority_16_never_commands_a_value(native_link, returned):
    peer, _, _, service, target = native_link
    if returned:
        service, peer, query = await setup(native_link, model="MS-VMA1630-0")
    else:
        options, _, _ = await pending_clock(native_link, model="MS-VMA1630-0")
        attach(peer)
        query = checkpoint.InstalledReview(
            **target, receipt_id=options.receipt_id, operation_id="verify-inactive-counter"
        )
    original = service.storage.receipt(query.receipt_id)
    peer.case = "neutral"
    with pytest.raises(ValueError, match="command"):
        await checkpoint.review(service, query)
    query = query.model_copy(update={"verify_inactive_priority_16": True})
    for condition in ("ok", "priority", "other", "active-16", "wrong-type", "active"):
        peer.case = condition
        with pytest.raises(ValueError, match="priority|inactive"):
            await checkpoint.review(service, query)
    peer.case = "neutral"
    first = await checkpoint.review(service, query)
    assert first["history"]["inactive_priority_16"] == {"type": "enumerated", "value": 0}
    peer.case = "ok"
    with pytest.raises(ValueError, match="priority"):
        await checkpoint.apply(service, confirm(first), installed=not returned)
    assert not peer.counters and service.storage.receipt(query.receipt_id) == original
    peer.case = "neutral"
    plan = await checkpoint.review(service, query)
    result = await checkpoint.apply(service, confirm(plan), installed=not returned)
    assert not result["pending"]
    assert peer.counters == [("binary-value,77", 33, None, None, 7)]
    assert result["latest_readback"]["status"] == ("recovered_original" if returned else "verified")


async def test_verify_inactive_priority_16_retains_uncertain_change(native_link):
    service, peer, query = await setup(native_link, model="MS-VMA1630-0")
    peer.case = "neutral-dropped"
    query = query.model_copy(update={"verify_inactive_priority_16": True})
    plan = await checkpoint.review(service, query)
    result = await checkpoint.apply(service, confirm(plan))
    assert (
        result["pending"] and result["events"][-1]["stage"] == "elapsed-checkpoint-review-required"
    )
    assert peer.counters == [("binary-value,77", 33, None, None, 7)]
    with pytest.raises(ValueError):
        await checkpoint.review(service, query)
    assert len(peer.counters) == 1


def test_verify_inactive_priority_16_needs_explicit_boolean():
    for cls in (checkpoint.InstalledReview, checkpoint.CheckpointReview):
        assert cls.model_fields["verify_inactive_priority_16"].default is False
        with pytest.raises(ValueError, match="verify_inactive_priority_16"):
            cls.model_validate({"verify_inactive_priority_16": 1})
    assert "verify_inactive_priority_16" not in checkpoint.CheckpointApply.model_fields


def test_only_installed_review_admits_a_strict_read_option():
    assert checkpoint.InstalledReview.model_fields["recover_missing_file_reply"].default is False
    assert "recover_missing_file_reply" not in checkpoint.CheckpointReview.model_fields
    assert "recover_missing_file_reply" not in checkpoint.CheckpointApply.model_fields
    with pytest.raises(ValidationError) as result:
        checkpoint.InstalledReview.model_validate({"recover_missing_file_reply": 1})
    assert any(
        e["loc"] == ("recover_missing_file_reply",) and e["type"] == "bool_type"
        for e in result.value.errors()
    )


@pytest.mark.parametrize("slow", [False, True])
async def test_delayed_device_reply_after_backup(native_link, monkeypatch, slow):
    peer, _, _, service, target = native_link
    options, original, _ = await pending_clock(native_link)
    attach(peer)
    query = checkpoint.InstalledReview(
        **target,
        receipt_id=options.receipt_id,
        operation_id="slow-identity-clock",
        slow_identity_reads=slow,
        recover_missing_file_reply=True,
    )
    request = peer.do_ReadPropertyRequest
    delayed = []

    async def respond(req):
        phase = service.active and service.active["phase"]
        if (
            phase == "checking saved data and the inactive counter after backup"
            and str(req.objectIdentifier) == query.device
            and int(req.propertyIdentifier) == 75
        ):
            delayed.append(req.apduInvokeID)
            await asyncio.sleep(0.17)
        return await request(req)

    monkeypatch.setattr(peer, "do_ReadPropertyRequest", respond)
    default = service.path.timeout
    assert default == 0.1
    if slow:
        plan = await checkpoint.review(service, query)
        assert plan["identity_read_seconds"] == 4
        assert not peer.counters
        result = await checkpoint.apply(service, confirm(plan), installed=True)
        assert not result["pending"]
        (intent,) = [e["detail"] for e in result["events"] if e["stage"] == checkpoint.EVENT]
        assert intent["identity_read_seconds"] == 4
        assert len(delayed) == 2
        assert peer.counters == [("binary-value,77", 33, None, None, 7)]
    else:
        with pytest.raises(ValueError, match="timed out.*inactive counter after backup"):
            await checkpoint.review(service, query)
        assert not peer.counters and service.storage.receipt(options.receipt_id) == original
        assert len(delayed) == 1
        await asyncio.sleep(0.1)
    assert service.path.timeout == default
    async with service.path._path(query) as session:
        assert "slow_identity_properties" not in session


@pytest.mark.parametrize("mode", ["review", "apply", "twice", "abort", "active", "default"])
@pytest.mark.parametrize("inactive_priority", [False, True])
async def test_installed_checkpoint_property_loss(
    native_link, monkeypatch, mode, inactive_priority
):
    from bacpypes3.apdu import AbortPDU, AbortReason

    from .test_native_elapsed_read_recovery import drop_reply

    peer, _, _, service, target = native_link
    model = "MS-VMA1630-0" if inactive_priority else "FX-PCV1630-0"
    options, data, _ = await pending_clock(native_link, model=model)
    attach(peer)
    if inactive_priority:
        peer.case = "neutral"
    query = checkpoint.InstalledReview(
        **target,
        receipt_id=options.receipt_id,
        operation_id="verify-installed-property",
        verify_inactive_priority_16=inactive_priority,
        **({} if mode == "default" else {"recover_missing_counter_reply": True}),
    )
    normal = peer.do_ReadPropertyRequest
    seen = []

    async def lose(req):
        if tuple(map(int, req.objectIdentifier)) != (5, 77) or int(req.propertyIdentifier) != 85:
            return await normal(req)
        seen.append(req.apduInvokeID)
        if mode == "abort" and len(seen) == 1:
            return await peer.response(
                AbortPDU(True, req.apduInvokeID, AbortReason.noResponse, context=req)
            )
        if len(seen) <= (2 if mode == "twice" else 1):
            return await drop_reply(peer, monkeypatch, normal, req)
        if mode == "active":
            peer.case = "active"
        return await normal(req)

    if mode != "apply":
        monkeypatch.setattr(peer, "do_ReadPropertyRequest", lose)
    if mode not in ("review", "apply"):
        with pytest.raises((ValueError, TimeoutError)):
            await checkpoint.review(service, query)
        assert len(seen) == (2 if mode in ("active", "twice") else 1)
        assert not peer.counters
        assert service.storage.receipt(options.receipt_id)["intent"] == data["intent"]
        return
    plan = await checkpoint.review(service, query)
    assert ("inactive_priority_16" in plan["history"]) == inactive_priority
    if mode == "apply":
        monkeypatch.setattr(peer, "do_ReadPropertyRequest", lose)
    result = await checkpoint.apply(service, confirm(plan), installed=True)
    assert not result["pending"] and len(seen) >= 2 and seen[0] != seen[1]
    assert peer.counters == [("binary-value,77", 33, None, None, 7)]
    (event,) = [e["detail"] for e in result["events"] if e["stage"] == checkpoint.EVENT]
    for label, context in [("review", plan), ("apply", event)]:
        log = context["counter_read_recovery"]
        assert log["maximum_extra_reads"] == 2
        assert len(log["attempts"]) == int(mode == label)
        if mode == label:
            (attempt,) = log["attempts"]
            assert attempt["property"] == 85 and attempt["received"] is True
    assert peer.counters == [("binary-value,77", 33, None, None, 7)]


def test_wait_is_opt_in_and_exactly_scoped():
    from types import SimpleNamespace

    with pytest.raises(ValidationError) as result:
        checkpoint.InstalledReview.model_validate({"slow_identity_reads": "true"})
    assert any(e["loc"] == ("slow_identity_reads",) for e in result.value.errors())
    service = SimpleNamespace(path=SimpleNamespace(timeout=6))
    session = {}
    options = checkpoint.InstalledReview.model_construct(device="device,99")
    assert checkpoint.identity_scope(service, options, session) == {} and not session
    options = options.model_copy(update={"slow_identity_reads": True})
    assert checkpoint.identity_scope(service, options, session) == {"identity_read_seconds": 6}
    values = session["slow_identity_properties"]
    assert ("device,99", "object-identifier") in values
    assert ("device,98", "object-identifier") not in values
    assert ("device,99", "present-value") not in values
    assert ("binary-value,77", "object-name") not in values


@pytest.mark.parametrize("supported", [True, False])
@pytest.mark.parametrize("model", ["FX-PCV1630-0", "MS-VMA1630-0"])
async def test_same_seconds_after_installing_a_retained_image(native_link, supported, model):
    import struct

    from .test_native_counter_readback import elapsed_peer
    from .test_native_snapshot_restore import (
        apply_request,
        consume_historical_storage,
        saved_request,
    )

    peer, _, _, service, target = native_link
    peer.metadata.update(
        {
            "model-name": model,
            "firmware-revision": "6.2.2.6" if supported else "6.2.0.1054",
        }
    )
    from .test_moi_parameters import parameters_source

    base = dict(zip((3, 11, 12), parameters_source(model=model, modules=1), strict=True))
    historical = with_counter(object_type=5, pid=33, label="Timer input", base=base)
    peer.files = copy.deepcopy(historical)
    cap = await service.capture(**target, operation_id="capture-counter-program")
    old, _ = service.storage.load(cap["id"])
    real_slot(peer.files, 4, struct.pack(">f", 22.5))
    consume_historical_storage(peer, historical)
    elapsed_peer(peer, "match")
    plan = await service.preview_snapshot_restore(
        **target, **saved_request(old), operation_id="review-another-application"
    )
    result = await service.apply_snapshot_restore(**apply_request(plan))
    assert result["pending"]
    rid = result["intent"]["id"]
    query = checkpoint.InstalledReview(
        **target, receipt_id=rid, operation_id="review-stored-seconds"
    )
    attach(peer)
    with pytest.raises(ValueError, match="pending installation"):
        await checkpoint.review(service, query)
    await service.reconcile(receipt_id=rid, operation_id="compare-saved-seconds")
    if not supported:
        with pytest.raises(ValueError, match="pending installation"):
            await checkpoint.review(service, query)
        assert not peer.counters
        query = checkpoint.InstalledReview(
            **query.model_dump(exclude={"expected_firmware"}), expected_firmware="6.2.0.1054"
        )
    else:
        with pytest.raises(ValueError, match="pending installation"):
            await checkpoint.review(
                service, query.model_copy(update={"expected_firmware": "6.2.0.1054"})
            )
        assert not peer.counters
    plan = await checkpoint.review(service, query)
    assert plan["identity"]["firmware-revision"] == query.expected_firmware
    assert plan["expected_firmware"] == query.expected_firmware
    await service.reconcile(receipt_id=rid, operation_id="later-saved-seconds")
    with pytest.raises(ValueError, match="newer observation"):
        await checkpoint.apply(service, confirm(plan), installed=True)
    assert not peer.counters
    observed = await checkpoint.apply(
        service, confirm(await checkpoint.review(service, query)), installed=True
    )
    assert not observed["pending"] and observed["latest_readback"]["status"] == "verified"
    assert observed["latest_readback"]["receipt_id"] == rid
    assert observed["latest_readback"]["intent_sha256"] == observed["intent"]["evidence_sha256"]
    assert peer.counters == [("binary-value,77", 33, None, None, 7)]


@pytest.mark.parametrize("model", ["FX-PCV1630-0", "MS-VMA1630-0"])
async def test_stale_and_active_counters_never_write(native_link, model):
    service, peer, query = await setup(native_link, model=model)
    for value in ("active", "unhealthy", "priority"):
        peer.case = value
        with pytest.raises(ValueError, match="inactive|health|command"):
            await checkpoint.review(service, query)
    peer.case = "ok"
    plan = await checkpoint.review(service, query)
    peer.case = "count"
    with pytest.raises(ValueError, match="history"):
        await checkpoint.apply(service, confirm(plan))
    peer.case = "ok"
    plan = await checkpoint.review(service, query)
    await service.reconcile(receipt_id=query.receipt_id, operation_id="another-observation")
    with pytest.raises(ValueError, match="newer"):
        await checkpoint.apply(service, confirm(plan))
    plan = await checkpoint.review(service, query)
    service.plans[plan["token"]]["expires"] = 0
    with pytest.raises(ValueError, match="expired"):
        await checkpoint.apply(service, confirm(plan))
    assert not peer.counters


@pytest.mark.parametrize("model", ["FX-PCV1630-0", "MS-VMA1630-0"])
@pytest.mark.parametrize("case", ["ok", "loss", "unchanged", "reject", "changed-pin"])
async def test_installed_620_counter_requires_firmware_and_saved_proof(native_link, model, case):
    from bms_tool.native_inline_monitor_transfer import ClockMonitorReview, MonitorApply, review

    from .test_native_counter_readback import elapsed_peer
    from .test_native_inline_monitor import observation_peer

    peer, _, _, service, target = native_link
    observation_peer(peer, "", model=model, firmware="6.2.0.1054")
    peer.files = with_counter(object_type=5, pid=33, label="Timer input", base=peer.files)
    elapsed_peer(peer, "match")
    cap = await service.capture(**target, operation_id="timer-before-clock")
    trial = await review(
        service,
        ClockMonitorReview(
            **target,
            operation_id="inspect-test-clock",
            first_instance=100,
            capture_id=cap["id"],
            snapshot_sha256=cap["snapshot_evidence_sha256"],
        ),
    )
    result = await service.apply_reviewed(
        MonitorApply(
            operation_id="transfer-test-clock",
            token=trial["token"],
            review_sha256=trial["review_sha256"],
            monitor_confirmed=True,
            application_transfer_confirmed=True,
        ),
        default_edit=False,
        inline_kind="inline-monitor",
    )
    assert result["pending"] and result["result"]["counter_readback"]["saved_seconds"] == 0
    rid = result["intent"]["id"]
    attach(peer)
    query = checkpoint.InstalledReview(
        **target, receipt_id=rid, expected_firmware="6.2.0.1054", operation_id="check-saved-time"
    )
    with pytest.raises(ValueError, match="pending installation"):
        await checkpoint.review(service, query)
    await service.reconcile(receipt_id=rid, operation_id="independent-check")
    with pytest.raises(ValueError, match="pending installation"):
        await checkpoint.review(service, query.model_copy(update={"expected_firmware": "6.2.2.6"}))
    plan = await checkpoint.review(service, query)
    assert plan["expected_firmware"] == "6.2.0.1054" and not peer.counters
    if case == "changed-pin":
        service.plans[plan["token"]]["options"].expected_firmware = "6.2.2.6"
        with pytest.raises(ValueError, match="firmware changed"):
            await checkpoint.apply(service, confirm(plan), installed=True)
        assert not peer.counters
        return
    peer.case = case
    mark, files = len(peer.events), peer.files.copy()
    outcome = await checkpoint.apply(service, confirm(plan), installed=True)
    assert outcome["pending"] == (case in ("unchanged", "reject"))
    assert outcome["intent"] == result["intent"] and outcome["result"] == result["result"]
    assert ("state", "start-restore") not in peer.events[mark:]
    assert files[3] == peer.files[3] and files[11] == peer.files[11]
    with pytest.raises(ValueError, match="pending installation"):
        await checkpoint.review(service, query)
    assert peer.counters == [("binary-value,77", 33, None, None, 7)]


@pytest.mark.parametrize("bad", [None, False, "6.2", "6.2.0.1055", "6.2.0.1054 "])
def test_firmware_pin_is_exact_and_only_on_the_installed_path(bad):
    data = {
        "operation_id": "elapsed-firmware",
        "receipt_id": "a" * 32,
        "address": "192.0.2.7",
        "device": "device,1",
    }
    assert checkpoint.InstalledReview(**data).expected_firmware == "6.2.2.6"
    with pytest.raises(ValidationError):
        checkpoint.InstalledReview(**data, expected_firmware=bad)
    with pytest.raises(ValidationError):
        checkpoint.CheckpointReview(**data, expected_firmware="6.2.0.1054")


def test_saved_receipt_requires_exact_seconds_and_unchanged_image():
    after = with_counter(object_type=5, pid=33, label="Timer input")
    # The fixture starts with unapplied saved edits. Build the returned original first.
    after[3] = ParameterApplication(after[3], after[11], after[12]).compile()[0]
    old = copy.deepcopy(after)
    real_slot(old, -5, bytes(4))
    counter = {"object": "binary-value,77", "seconds": 7}
    checkpoint.confirm_saved(old, after, counter)
    with pytest.raises(ValueError, match="stored seconds"):
        checkpoint.confirm_saved(old, old, counter)
    with pytest.raises(ValueError, match="elapsed selector"):
        checkpoint.confirm_saved(old, after, {**counter, "object": "binary-value,76"})
    with pytest.raises(ValueError, match="layout"):
        checkpoint.confirm_saved(old, {**after, 3: after[3] + bytes(1)}, counter)


@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "missing",
        "incomplete",
        "stale",
        "other",
        "wrong-object",
        "missing-field",
        "invalid-class",
        "wrong-pid",
        "corrupt",
        "directory",
        "old-dynamic",
        "unrelated",
        "wrong-offset",
        "missing-counter",
        "extra",
        "not-finite",
        "layout",
        "non-real",
    ],
)
def test_counter_with_new_calibrated_offset_needs_live_agreement(fault):
    after = with_counter(object_type=5, pid=33, label="Timer input")
    after[3] = ParameterApplication(after[3], after[11], after[12]).compile()[0]
    old = after.copy()
    real_slot(old, -5, bytes(4))
    add_saved_real(after, 570, 3506, -0.125)
    # This fixture does not declare a separate external object identifier.
    offset = len(old[11])
    directory = bytearray(after[11])
    directory[offset + 2 : offset + 6] = ((570 << 22) | 73).to_bytes(4, "big")
    old[3] = after[3]
    counter = {"object": "binary-value,77", "seconds": 7}
    (field,) = checkpoint.calibration.candidates(after[3])
    sample = dict(field, live_value=-0.125, status="ok")
    observed = dict(
        profile=checkpoint.calibration.PROFILE,
        complete=True,
        total=1,
        fields=[sample],
        read_only=True,
        field_writes=False,
    )
    if fault == "missing":
        observed = None
    elif fault == "incomplete":
        observed["complete"] = False
    elif fault == "stale":
        sample["live_value"] = -0.124
    elif fault == "other":
        sample["record_ref"] = "other"
    elif fault == "wrong-object":
        directory[offset + 2 : offset + 6] = ((2 << 22) | 73).to_bytes(4, "big")
    elif fault == "missing-field":
        observed["fields"] = []
    elif fault == "invalid-class":
        directory[offset + 11] ^= 1
    elif fault == "wrong-pid":
        directory[offset + 7] ^= 1
    elif fault == "corrupt":
        after[12] = after[12][:-1] + bytes([after[12][-1] ^ 1])
    elif fault == "directory":
        directory[offset - 1] ^= 1
    elif fault == "old-dynamic":
        after[12] = bytes([after[12][0] ^ 1]) + after[12][1:]
    elif fault == "unrelated":
        real_slot(after, 4, bytes(4))
    elif fault == "wrong-offset":
        directory[offset + 13] ^= 1
    elif fault == "missing-counter":
        real_slot(after, -10, bytes(4))
    elif fault == "extra":
        directory.extend(directory[offset:])
    elif fault == "not-finite":
        sample["live_value"] = float("nan")
    elif fault == "layout":
        after[3] += bytes(1)
    elif fault == "non-real":
        directory[offset + 9] = 2
    after[11] = bytes(directory)
    frozen = copy.deepcopy((old, after))
    if fault == "none":
        checkpoint.confirm_saved(old, after, counter, live=observed)
    else:
        with pytest.raises(ValueError):
            checkpoint.confirm_saved(old, after, counter, live=observed)
    assert frozen == (old, after)


def test_counter_and_value_are_never_chosen_by_caller():
    for field in ("elapsed_seconds", "object_id", "priority", "value", "property_id"):
        with pytest.raises(ValidationError):
            checkpoint.CheckpointApply(
                operation_id="checkpoint-test",
                token="a" * 32,
                review_sha256="3" * 64,
                same_elapsed_seconds_confirmed=True,
                **{field: 0},
            )
