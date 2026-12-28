"""An idle grouped installation can retain the most recent reviewed elapsed time."""

from types import MethodType

import pytest
from bacpypes3.apdu import ReadPropertyACK, SimpleAckPDU
from bacpypes3.basetypes import DateTime, PriorityArray, PriorityValue
from bacpypes3.constructeddata import Any
from bacpypes3.primitivedata import Enumerated, Unsigned
from bms_tool import native_elapsed_checkpoint as timer

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_elapsed_checkpoint import confirm
from .test_native_parallel_occupancy_history import exercise, group, slot


def missing_seconds(peer, released, *, changes=8, seconds=311):
    restarted = False
    restore = peer.do_ReinitializeDeviceRequest
    read_previous = peer.do_ReadPropertyRequest
    sent = []

    async def zero(self, request):
        nonlocal restarted
        await restore(request)
        if str(request.reinitializedStateOfDevice) == "end-restore":
            restarted = True
            assert self.files[12][-10:] == slot(changes) + slot(seconds)
            self.files[12] = self.files[12][:-5] + slot(0)

    async def read(self, req):
        pid = int(req.propertyIdentifier)
        if tuple(req.objectIdentifier) != (5, 974):
            return await read_previous(req)
        if released and restarted and pid == 87:
            value = PriorityArray([PriorityValue(null=()) for _ in range(16)])
        elif pid in (16, 36, 114, 115):
            value = (
                Enumerated(0) if pid == 36 else DateTime(date=(125, 1, 6, 1), time=(12, 0, 0, 0))
            )
        else:
            return await read_previous(req)
        await self.response(
            ReadPropertyACK(
                context=req,
                objectIdentifier=req.objectIdentifier,
                propertyIdentifier=req.propertyIdentifier,
                propertyValue=Any(value),
            )
        )

    async def write(self, req):
        sent.append(
            (
                str(req.objectIdentifier),
                int(req.propertyIdentifier),
                req.propertyArrayIndex,
                req.priority,
                int(req.propertyValue.cast_out(Unsigned)),
            )
        )
        assert sent == [("binary-value,974", 33, None, None, seconds)]
        assert self.files[12][-10:] == slot(changes) + slot(0)
        self.files[12] = self.files[12][:-5] + slot(seconds)
        await self.response(SimpleAckPDU(context=req))

    peer.do_ReadPropertyRequest = MethodType(read, peer)
    peer.do_WritePropertyRequest = MethodType(write, peer)
    peer.do_ReinitializeDeviceRequest = MethodType(zero, peer)
    return sent


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "released,unchanged", [(False, False), (True, False), (False, True), (True, True)]
)
async def test_measured_timer_after_confirmed_parallel_observation(
    native_link, monkeypatch, released, unchanged
):
    peer, _, _, native, target = native_link
    if unchanged:
        from . import test_native_parallel_occupancy_history as peer_history

        initial = peer_history.with_occupancy

        def saved_timer(files):
            original = initial(files)
            original[12] = original[12][:-10] + slot(8) + slot(311)
            return original

        monkeypatch.setattr(peer_history, "with_occupancy", saved_timer)
    _, plan, app, values = await exercise(native_link, monkeypatch, combined=unchanged)
    source = dict(peer.files)
    sent = missing_seconds(peer, released)
    first = await group.install(native, plan, True)
    assert first["pending"] and first["result"]["counter_readback"]["live_seconds"] == 311, first[
        "result"
    ]
    it = first["intent"]
    rid = it["id"]
    check = await native.reconcile(receipt_id=rid, operation_id="read-original-zero-again")
    assert check["pending"] and check["latest_readback"]["counter_readback"]["saved_seconds"] == 0
    assert peer.files[3] == app
    assert source[12][-10:] == (slot(8) + slot(311) if unchanged else slot(6) + slot(223))
    before = dict(peer.files)
    args = timer.InstalledReview(
        **target,
        operation_id="check-measured-timer",
        receipt_id=rid,
        expected_firmware=it["identity"]["firmware-revision"],
        verify_inactive_priority_16=not released,
    )
    if unchanged:
        plain = await timer.review(native, args)
        assert plain["counter"]["seconds"] == 311
        assert "measured_history_sha256" not in plain
    else:
        with pytest.raises(ValueError, match="original did not store"):
            await timer.review(native, args)
    assert not sent
    digest = it["compilation"]["fan_history"]["evidence_sha256"]
    with pytest.raises(ValueError, match="measured history"):
        await timer.review(native, args.model_copy(update={"measured_history_sha256": "0" * 64}))
    args = args.model_copy(update={"measured_history_sha256": digest})
    review = await timer.review(native, args)
    assert ("inactive_priority_16" in review["history"]) is not released
    assert review["counter"]["seconds"] == 311 and review["history"]["change_count"] == 8
    assert review["measured_history_sha256"] == it["compilation"]["fan_history"]["evidence_sha256"]
    assert not sent
    after = await timer.apply(native, confirm(review), installed=True)
    assert not after["pending"] and after["latest_readback"]["status"] == "verified", after[
        "events"
    ][-1]
    assert sent == [("binary-value,974", 33, None, None, 311)]
    assert peer.files == {**before, 12: before[12][:-5] + slot(311)}
    assert native.storage.load(it["backup_id"])[1] == source
    assert after["latest_readback"]["fan_history_readback"]["matched"]
    with pytest.raises(ValueError):
        await timer.review(native, args)
    assert len(sent) == 1


@pytest.mark.parametrize("fault", ["count", "relay", "proof", "rollback", "zero", "odd"])
def test_matching_timer_requires_complete_fan_cycles(fault):
    from bms_tool import native_measured_elapsed as measured
    from bms_tool import native_parallel_totals as totals

    from .test_native_parallel_occupancy_history import original

    files, source, _, _ = original()
    points, saved, _ = totals.retained(files, source["identity"], include_occupancy=True)
    current = {
        key: {"changes": row["changes"] + 2, "seconds": row["seconds"] + 88}
        for key, row in saved.items()
    }
    zone = totals.OCCUPANCY
    current[zone] = dict(saved[zone])
    if fault == "count":
        current[zone]["changes"] += 2
    elif fault == "relay":
        current["fan_command"]["seconds"] = saved["fan_command"]["seconds"]
    elif fault == "proof":
        current["fan_status"]["changes"] += 2
    elif fault == "rollback":
        current[zone]["seconds"] -= 1
    elif fault == "zero":
        saved[zone]["seconds"] = current[zone]["seconds"] = 0
    elif fault == "odd":
        for key in totals.POINTS:
            current[key]["changes"] += 1
    pair = [current, current]
    rows, _ = totals.compare(points, saved, pair)
    proof = {
        "measurement": {"points": rows, "samples": pair},
        "evidence_sha256": "a" * 64,
        "result_native_sha256": "b" * 64,
        "result_sha256": "c" * 64,
    }
    intent = {
        "change_kind": "inline-grouped-valve",
        "native_payload_sha256": proof["result_native_sha256"],
        "payload_sha256": proof["result_sha256"],
        "compilation": {"parallel_fan": True, "fan_history": proof},
        "fan_history_confirmed": True,
        "fan_history_preflight": {"matched": True, "samples": pair, "missed_reads": []},
    }
    with pytest.raises(ValueError, match="timer differs"):
        measured.measured(intent, proof["evidence_sha256"], points[zone], current[zone]["seconds"])


@pytest.mark.parametrize("index", range(6))
def test_measured_checkpoint_rejects_any_other_saved_difference(index):
    from bms_tool import native_measured_elapsed as measured
    from bms_tool import native_parallel_totals as totals

    from .test_native_parallel_occupancy_history import original

    files, source, _, _ = original()
    points, saved, _ = totals.retained(files, source["identity"], include_occupancy=True)
    values = {
        key: {"changes": row["changes"] + 2, "seconds": row["seconds"] + 88}
        for key, row in saved.items()
    }
    rows, status = totals.compare(points, saved, [values, values])
    assert status == "live_ahead"
    measured.saved_values(files, rows, before=True)
    numbers = [v[k] for v in values.values() for k in totals.FIELDS]
    assert numbers[-1] == 311
    numbers[-1] = 0

    def image():
        return {**files, 12: files[12][:-30] + b"".join(slot(v) for v in numbers)}

    measured.saved_values(image(), rows, before=False)
    numbers[index] += 1
    with pytest.raises(ValueError, match="totals differ"):
        measured.saved_values(image(), rows, before=False)


@pytest.mark.parametrize(
    "case", ["released", "inactive", "higher", "active", "wrong_type", "short"]
)
def test_inactive_temporary_ownership(case):
    from bms_tool.native_parallel_totals import inactive_owner

    slots = [PriorityValue(null=()) for _ in range(16)]
    if case == "released":
        assert inactive_owner(slots) == {}
        return
    if case == "short":
        slots.pop()
    elif case == "higher":
        slots[8] = PriorityValue(enumerated=0)
    elif case == "wrong_type":
        slots[15] = PriorityValue(unsigned=0)
    else:
        slots[15] = PriorityValue(enumerated=int(case == "active"))
    if case == "inactive":
        assert inactive_owner(slots) == {"inactive_priority_16": {"type": "enumerated", "value": 0}}
    else:
        with pytest.raises(ValueError, match="priority"):
            inactive_owner(slots)


@pytest.mark.asyncio
async def test_owner_must_be_stable_between_counter_reads(monkeypatch):
    from bms_tool import native_parallel_totals as totals

    owners = iter([{}, {"inactive_priority_16": {"type": "enumerated", "value": 0}}])

    async def owner(*args):
        return next(owners)

    class Peer:
        async def input_atomic(self, *args):
            return 1

    monkeypatch.setattr(totals, "read_station", owner)
    with pytest.raises(ValueError, match="ownership changed"):
        await totals.sample_pair(Peer(), None, {}, {totals.OCCUPANCY: "binary-value,974"})
