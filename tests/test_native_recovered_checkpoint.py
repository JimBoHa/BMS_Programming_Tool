"""Recover an interrupted file, then verify an existing timer without another program transfer."""

import copy
import struct

import pytest
from bacpypes3.apdu import WritePropertyRequest
from bacpypes3.primitivedata import Unsigned
from bms_tool import native_elapsed_checkpoint as checkpoint
from bms_tool import native_interrupted_restore as recovery
from pydantic import ValidationError

from .test_moi_parameters import parameters_source
from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_counter_readback import elapsed_peer
from .test_native_default_transfer import NativeRouter, mutations
from .test_native_elapsed_checkpoint import attach, confirm
from .test_native_interrupted_restore import partial, request
from .test_native_order_recovery_transfer import selected_target
from .test_native_snapshot_restore import (
    consume_historical_storage,
    real_slot,
    saved_request,
    with_counter,
)


class CounterRouter(NativeRouter):
    def extra_request(self, request):
        return (
            isinstance(request, WritePropertyRequest)
            and str(request.objectIdentifier) == "binary-value,77"
            and int(request.propertyIdentifier) == 33
            and request.propertyArrayIndex is None
            and request.priority is None
            and int(request.propertyValue.cast_out(Unsigned)) == 7
        )


async def resumed(link, target, *, model="MS-VMA1630-0", firmware="6.2.0.1054"):
    peer, _, _, native, _ = link
    peer.metadata.update({"model-name": model, "firmware-revision": firmware})
    base = dict(zip((3, 11, 12), parameters_source(model=model, modules=96), strict=True))
    original = with_counter(object_type=5, pid=33, label="Timer input", base=base)
    peer.files = copy.deepcopy(original)
    cap = await native.capture(**target, operation_id="capture-existing-program")
    old, _ = native.storage.load(cap["id"])
    real_slot(peer.files, 4, struct.pack(">f", 22.5))
    consume_historical_storage(peer, original)
    elapsed_peer(peer, "match")
    proposed = await native.preview_snapshot_restore(
        **target, **saved_request(old), operation_id="review-previous-program"
    )
    interrupted, first = await partial(link, target, drop_on_wire=True, plan=proposed)
    assert len(peer.stage) == 2 * first["events"][-1]["detail"]["bytes"]
    completed = await recovery.apply(native, request(await recovery.review(native, interrupted)))
    assert completed["pending"] and completed["result"] == first["result"]
    assert completed["latest_readback"]["counter_readback"]["live_seconds"] == 7
    attach(peer)
    query = checkpoint.InstalledReview(
        **target,
        receipt_id=interrupted.receipt_id,
        operation_id="review-after-recovery",
        expected_firmware=firmware,
        verify_recovered_restore=True,
    )
    with pytest.raises(ValueError, match="twice"):
        await checkpoint.review(native, query)
    receipt = await native.reconcile(receipt_id=query.receipt_id, operation_id="another-read")
    assert receipt["pending"] and receipt["result"] == first["result"]
    return query, receipt


@pytest.mark.parametrize("routed", [False, True])
async def test_recovered_file_retains_outcome_and_saves_one_timer(native_link, routed):
    peer, _, _, native, _ = native_link
    async with selected_target(native_link, routed, router=CounterRouter) as target:
        query, before = await resumed(
            native_link,
            target,
            model="MS-VMA1630-0" if routed else "FX-PCV1630-0",
            firmware="6.2.0.1054" if routed else "6.2.2.6",
        )
        prior = list(mutations(peer))
        with pytest.raises(ValueError, match="pending installation"):
            await checkpoint.review(
                native, query.model_copy(update={"verify_recovered_restore": False})
            )
        plan = await checkpoint.review(native, query)
        assert plan["verify_recovered_restore"] is True
        assert not peer.counters
        response = await checkpoint.apply(native, confirm(plan), installed=True)
        after = native.storage.receipt(query.receipt_id)
        assert response == after
        assert peer.counters == [("binary-value,77", 33, None, None, 7)], response["events"][-1]
        assert mutations(peer) == prior
        assert after["result"] == before["result"]
        assert after["events"][: len(before["events"])] == before["events"]
        assert not after["pending"] and after["latest_readback"]["status"] == "verified"
        with pytest.raises(ValueError, match="unused"):
            await checkpoint.apply(native, confirm(plan), installed=True)
        assert len(peer.counters) == 1


async def test_reject_changed_or_misordered_recovery_evidence(native_link):
    from bms_tool.native_recovered_checkpoint import recovered_source

    peer, _, _, native, target = native_link
    query, receipt = await resumed(native_link, target)
    assert recovered_source(native, query, receipt)[3]["seconds"] == 7
    before = list(mutations(peer))
    cursor = {e["stage"]: i for i, e in enumerate(receipt["events"])}
    for label, key, value in (
        ("dispatch-application-block", "offset", 17),
        ("interrupted-recovery-intent", "partial_sha256", "0" * 64),
        ("interrupted-recovery-intent", "partial_bytes", False),
        ("interrupted-recovery-intent", "restart_at", 1),
        ("interrupted-recovery-intent", "restart_at", False),
        ("interrupted-recovery-intent", "operation_id", None),
        ("interrupted-recovery-intent", "review_sha256", []),
        ("interrupted-recovery-intent", "application_transfer_confirmed", False),
        ("interrupted-recovery-intent", "identical_restart_confirmed", False),
        ("interrupted-recovery-intent", "last_event_sha256", "1" * 64),
        ("interrupted-recovery-intent", "source_id", "0" * 32),
        ("interrupted-ack-start-restore", "source", "100:22"),
        ("interrupted-dispatch-application-block", "payload_sha256", "0" * 64),
        ("interrupted-application-file-acknowledged", "file", 12),
        ("interrupted-dispatch-end-restore", "service", 7),
        ("interrupted-ack-end-restore", "response_apdu_hex", "200114ff"),
        ("restore-readiness-read", "system_status", 4),
        ("readback", "expected_native_sha256", "1" * 64),
    ):
        changed = copy.deepcopy(receipt)
        changed["events"][cursor[label]]["detail"][key] = value
        changed["latest_readback"] = changed["events"][-1]["detail"]
        with pytest.raises(ValueError):
            recovered_source(native, query, changed)
    for index in range(len(receipt["events"])):
        changed = copy.deepcopy(receipt)
        del changed["events"][index]
        with pytest.raises(ValueError):
            recovered_source(native, query, changed)
    for stage in (
        "elapsed-checkpoint-intent",
        "interrupted-incomplete",
        "interrupted-recovery-intent",
    ):
        changed = copy.deepcopy(receipt)
        changed["events"].insert(-1, {**changed["events"][-1], "stage": stage})
        with pytest.raises(ValueError):
            recovered_source(native, query, changed)
    with pytest.raises(ValueError, match="firmware"):
        await checkpoint.review(native, query.model_copy(update={"expected_firmware": "6.2.2.6"}))
    assert not peer.counters and mutations(peer) == before


@pytest.mark.parametrize("case", ["busy", "priority", "reject", "loss", "new-read", "option"])
async def test_no_second_send_or_stale_write(native_link, case):
    peer, _, _, native, target = native_link
    query, first = await resumed(native_link, target)
    start = list(mutations(peer))
    plan = await checkpoint.review(native, query)
    if case == "new-read":
        await native.reconcile(receipt_id=query.receipt_id, operation_id="change-readback-tip")
    elif case == "option":
        native.plans[plan["token"]]["options"].verify_recovered_restore = False
    elif case == "busy":
        original = peer.do_WritePropertyRequest

        async def silent(request):
            peer.counters.append((str(request.objectIdentifier), int(request.propertyIdentifier)))

        peer.do_WritePropertyRequest = silent
    else:
        peer.case = case
    if case in ("priority", "new-read", "option"):
        with pytest.raises(ValueError):
            await checkpoint.apply(native, confirm(plan), installed=True)
        assert not peer.counters
    else:
        result = await checkpoint.apply(native, confirm(plan), installed=True)
        if case == "busy":
            peer.do_WritePropertyRequest = original
        assert result["pending"] == (case != "loss")
        assert result["result"] == first["result"]
        assert len(peer.counters) == 1
        with pytest.raises(ValueError):
            await checkpoint.review(native, query)
    with pytest.raises(ValueError):
        await checkpoint.apply(native, confirm(plan), installed=True)
    assert mutations(peer) == start and len(peer.counters) <= 1


@pytest.mark.parametrize("invalid", [1, "true", None])
def test_recovered_restore_opt_in_is_strict(invalid):
    fields = dict(
        address="127.0.0.1:49180",
        device="device,42",
        operation_id="timer-verify",
        receipt_id="a" * 32,
    )
    assert not checkpoint.InstalledReview(**fields).verify_recovered_restore
    with pytest.raises(ValidationError):
        checkpoint.InstalledReview(**fields, verify_recovered_restore=invalid)
    with pytest.raises(ValidationError):
        checkpoint.CheckpointReview(**fields, verify_recovered_restore=True)
