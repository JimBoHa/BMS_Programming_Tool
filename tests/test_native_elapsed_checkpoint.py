"""A positive exact counter checkpoint never selects a present value, time or priority."""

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


async def setup(link):
    peer, _, _, native, target = link
    options, old, original = await pending_clock(link)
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
async def test_checkpoint_confirmation_depends_on_actual_storage(native_link, fault):
    service, peer, query = await setup(native_link)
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


async def test_stale_and_active_counters_never_write(native_link):
    service, peer, query = await setup(native_link)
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
