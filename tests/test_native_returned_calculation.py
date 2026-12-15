"""Use a new measurement and a new review for the one valve wire after an original return."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from bacpypes3.apdu import AtomicWriteFileACK
from bms_tool import application_files as files
from bms_tool import native_elapsed_checkpoint as timer
from bms_tool import native_inline_grouped_valve as valve
from bms_tool import native_returned_calculation as restored
from bms_tool.moi_identity import MoiIdentity, sha

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_default_transfer import mutations
from .test_native_elapsed_checkpoint import confirm
from .test_native_inline_grouped import capture
from .test_native_inline_grouped_readback import check_receipt
from .test_native_measured_elapsed import missing_seconds
from .test_native_valve_return import accept, interrupted


@pytest.mark.parametrize("result", ["complete", "wrong-offset", "lost", "ordinary"])
async def test_leave_room_only_after_matching_blocks(monkeypatch, result):
    log = []

    async def delay(seconds):
        log.append(("delay", seconds))

    async def exchange(session, request, expected, *, before_send):
        assert expected is AtomicWriteFileACK
        at = int(request.accessMethod.streamAccess.fileStartPosition)
        before_send(request)
        if at == 32 and result == "lost":
            raise TimeoutError("Missing reply")
        got = at + 1 if at == 32 and result == "wrong-offset" else at
        log.append(("ack", got))
        return AtomicWriteFileACK(fileStartPosition=got)

    monkeypatch.setattr(files, "asyncio", SimpleNamespace(sleep=delay))
    writer = files.ApplicationFiles(None, writable_files={3})
    writer.exchange = exchange

    def sent(detail, packet):
        log.append(("dispatch", detail["offset"]))

    async def write():
        return await writer.write(
            {}, 3, b"x" * 76, chunk=32, before_send=sent, paced=result != "ordinary"
        )

    if result in ("lost", "wrong-offset"):
        with pytest.raises(TimeoutError if result == "lost" else ValueError):
            await write()
    else:
        assert (await write())["bytes"] == 76
    pause = [("delay", 0.25)] if result != "ordinary" else []
    expected = [("dispatch", 0), ("ack", 0), *pause, ("dispatch", 32)]
    if result == "wrong-offset":
        expected.append(("ack", 33))
    elif result != "lost":
        expected.extend([("ack", 32), *pause, ("dispatch", 64), ("ack", 64)])
    assert log == expected


@pytest.mark.parametrize("checkpoint", [False, True])
async def test_only_fresh_trace_connects_a_verified_return(native_link, monkeypatch, checkpoint):
    peer, _, _, native, target = native_link
    trial, old, record, sent = await interrupted(native_link, monkeypatch, timer_loss=checkpoint)
    source = trial["intent"]
    it = record["intent"]
    rid = it["id"]
    if checkpoint:
        with pytest.raises(ValueError, match="confirmed return"):
            restored.binding(native, source, rid)
        for n in (1, 2):
            await native.reconcile(receipt_id=rid, operation_id=f"confirm-original-{n}")
        plan = await timer.review(
            native,
            timer.InstalledReview(
                **target,
                receipt_id=rid,
                operation_id="verify-original-timer",
                expected_firmware=it["identity"]["firmware-revision"],
                verify_returned_valve=True,
                verify_inactive_priority_16=True,
            ),
        )
        record = await timer.apply(native, confirm(plan), installed=True)
        assert not record["pending"] and len(sent) == 1
    original = deepcopy(peer.files)
    before = list(mutations(peer))
    proof = restored.binding(native, source, rid)
    assert proof["native_sha256"] == sha(MoiIdentity(original[3]).data)
    assert proof["observation_sha256"] == source["native_payload_sha256"]
    for wrong in (
        "status",
        "proposed_change_verified",
        "operational",
        "native_sha256",
        "system_status",
    ):
        fake = deepcopy(record)
        fake["latest_readback"][wrong] = None
        with pytest.raises(ValueError):
            restored._confirmed(native, source, fake, None)
    with pytest.raises(ValueError):
        restored.binding(native, source, source["id"])
    other = SimpleNamespace(bacnet=SimpleNamespace(config={}))
    with pytest.raises(ValueError, match="route"):
        restored.binding(other, source, rid)
    current = await capture(native, target, "backup-restored-calculation")
    options = old.model_copy(update={**current, "recovered_valve_receipt_id": rid})
    with pytest.raises(ValueError, match="latest"):
        valve.binding(native, old, it["identity"])
    with pytest.raises(ValueError, match="latest"):
        valve.binding(native, options, it["identity"])
    assert mutations(peer) == before
    completed = []

    async def connect(fresh, tick):
        assert fresh["returned_calculation"] == proof and fresh["controls_outputs"] is False
        with pytest.raises(ValueError, match="latest"):
            valve.binding(native, options, it["identity"])
        selection = options.model_copy(update={"observation_sha256": fresh["evidence_sha256"]})
        with pytest.raises(ValueError, match="control drawing"):
            await valve.review(
                native, selection.model_copy(update={"control_draft_sha256": "0" * 64})
            )
        plan = await valve.review(native, selection)
        assert plan["compilation"]["observation"]["returned_calculation"] == proof
        assert plan["payload_sha256"] == it["payload_sha256"]
        assert (
            len(plan["compilation"]["connections"]) == 1
            and not plan["compilation"]["added_objects"]
        )
        assert mutations(peer) == before
        # The authored UDP peer shares its 100 ms loop with the client.
        # Decode the independent, previously reviewed image before dispatch.
        # The peer still keys on every byte of the new received stream.
        expected = valve.reconstruct(native, it)
        assert sha(expected) == plan["payload_sha256"]
        peer.decode_image(expected)
        latest = missing_seconds(peer, False) if checkpoint else []
        result = await native.apply_reviewed(
            accept(plan), default_edit=False, inline_kind=valve.KIND
        )
        assert peer.files[3] == expected
        if checkpoint:
            assert result["pending"] and result["result"]["counter_readback"]["saved_seconds"] == 0
            new_id = result["intent"]["id"]
            await native.reconcile(receipt_id=new_id, operation_id="inspect-new-valve-timer")
            save = await timer.review(
                native,
                timer.InstalledReview(
                    **target,
                    receipt_id=new_id,
                    operation_id="check-the-new-valve-timer",
                    expected_firmware=it["identity"]["firmware-revision"],
                    verify_inactive_priority_16=True,
                ),
            )
            assert save["image"] == "installed"
            result = await timer.apply(native, confirm(save), installed=True)
            assert result["latest_readback"]["status"] == "verified" and not result["pending"]
            assert sent == latest == [("binary-value,974", 33, None, None, 311)]
        else:
            assert result["result"]["status"] == "verified" and not result["pending"], result[
                "result"
            ]
        assert result["intent"]["id"] != rid and native.storage.receipt(rid) == record
        assert valve.reconstruct(native, result["intent"]) == peer.files[3]
        assert peer.files[11] == original[11] and peer.files[12] == original[12]
        with pytest.raises(ValueError, match="transfer"):
            restored.binding(native, source, rid)
        with pytest.raises(ValueError):
            await native.apply_reviewed(accept(plan), default_edit=False, inline_kind=valve.KIND)
        completed.append(result)

    await check_receipt(
        peer, native, target, monkeypatch, trial, after_proof=connect, recovery_id=rid
    )
    assert len(completed) == 1
    assert (
        mutations(peer).count(("state", "start-restore"))
        == before.count(("state", "start-restore")) + 1
    )
