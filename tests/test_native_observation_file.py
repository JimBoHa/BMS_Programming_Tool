"""One optional missing File 3 reply across an entire read-only observation."""

import asyncio

import pytest
from bacpypes3.apdu import AbortPDU, AbortReason, ComplexAckPDU, SimpleAckPDU
from bms_tool import native_window_observation as monitor
from bms_tool.device_details import DeviceDetailsRequest
from bms_tool.moi_identity import MoiIdentity, sha
from bms_tool.native_inline_grouped_readback import GroupedReadback
from bms_tool.property_evidence import PropertyEvidence

from .test_native_applications import native_link as native_link  # noqa: F401


async def lose_file_reply(peer, patch, handler, packet):
    # Complete the server transaction, dropping only the outgoing reply.
    # Discarding a request in its handler leaves the peer waiting for a
    # response, so a subsequent wrap of the invoke ID loses a second request.
    forward = peer.asap.request
    lost = []

    async def discard(response):
        if isinstance(response, ComplexAckPDU) and response.apduInvokeID == packet.apduInvokeID:
            lost.append(response.apduInvokeID)
            return
        await forward(response)

    with patch.context() as local:
        local.setattr(peer.asap, "request", discard)
        await handler(packet)
    assert lost == [packet.apduInvokeID]


@pytest.mark.parametrize("model", [monitor.ObserveWindow, GroupedReadback])
async def test_observation_recovery_is_explicit_and_limited_to_read_only_requests(
    native_link, model
):
    _, _, _, _, target = native_link
    options = {**target, "operation_id": "observe-file-coverage", "receipt_id": "1" * 32}
    assert model(**options).recover_missing_file_reply is False
    assert model(**options, recover_missing_file_reply=True).recover_missing_file_reply is True
    for bad in ("true", 0, 1, None):
        with pytest.raises(ValueError, match="recover_missing_file_reply"):
            model(**options, recover_missing_file_reply=bad)
    with pytest.raises(ValueError, match="recover_missing_file_reply"):
        DeviceDetailsRequest(**target, recover_missing_file_reply=True)


@pytest.mark.parametrize(
    "mode",
    ["normal", "recover", "ordinary", "twice", "abort", "wrong", "other", "bad-image", "cancel"],
)
async def test_only_local_silence_can_spend_one_read_on_the_same_offset(
    native_link, monkeypatch, mode
):
    peer, _, _, native, target = native_link
    ordinary = peer.do_AtomicReadFileRequest
    reads = []
    intent = {"native_payload_sha256": sha(MoiIdentity(peer.files[3]).data)}
    recovery = None if mode == "ordinary" else []
    blocked = asyncio.Event()

    async def server(packet):
        part = packet.accessMethod.streamAccess
        offset = int(part.fileStartPosition)
        reads.append(
            (
                int(packet.fileIdentifier[1]),
                offset,
                int(part.requestedOctetCount),
                packet.apduInvokeID,
            )
        )
        if mode == "normal" or offset != 64:
            return await ordinary(packet)
        attempts = sum(row[1] == offset for row in reads)
        if attempts == 1:
            if mode == "abort":
                await peer.response(
                    AbortPDU(True, packet.apduInvokeID, AbortReason.noResponse, context=packet)
                )
            if mode == "wrong":
                part.fileStartPosition = offset + 1
                await ordinary(packet)
            if mode == "other":
                ack = SimpleAckPDU(context=packet)
                ack.apduService = 7
                await peer.response(ack)
            return
        if mode == "cancel":
            blocked.set()
            return
        if mode == "twice":
            return
        return await ordinary(packet)

    monkeypatch.setattr(peer, "do_AtomicReadFileRequest", server)
    opts = DeviceDetailsRequest(**target)
    mark = len(peer.events)
    async with native.path._path(opts) as session:
        PropertyEvidence.pin(session, opts.router)

        async def compare():
            await monitor.compare_file(native, session, intent, 128, recovery)

        if mode == "cancel":
            task = asyncio.create_task(compare())
            try:
                await asyncio.wait_for(blocked.wait(), 2)
            finally:
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
        elif mode in ("normal", "recover"):
            await compare()
        elif mode == "bad-image":
            intent["native_payload_sha256"] = "0" * 64
            with pytest.raises(ValueError, match="no longer matches"):
                await compare()
        else:
            with pytest.raises((ValueError, TimeoutError)):
                await compare()
        assert not session["app"]._requests
    selected = [row for row in reads if row[1] == 64]
    charged = mode in ("recover", "twice", "bad-image", "cancel")
    assert len(selected) == (2 if charged else 1)
    assert all(row[:3] == (3, 64, 64) for row in selected)
    if charged:
        (event,) = recovery
        assert event["offset"] == 64 and event["file"] == 3
        assert (
            event["original_invoke_id"]
            == selected[0][3]
            != selected[1][3]
            == event["additional_invoke_id"]
        )
        assert event["verified"] is (mode in ("recover", "bad-image"))
    else:
        assert not recovery
    assert all(event[:2] == ("read", 3) for event in peer.events[mark:])
    assert not native.storage.receipts()


async def test_second_file_comparison_cannot_spend_the_same_allowance_again(
    native_link, monkeypatch
):
    peer, _, _, native, target = native_link
    normal = peer.do_AtomicReadFileRequest
    offsets = []

    async def dropped(packet):
        offset = int(packet.accessMethod.streamAccess.fileStartPosition)
        offsets.append(offset)
        if offset == 0 and offsets.count(0) in (1, 3):
            return await lose_file_reply(peer, monkeypatch, normal, packet)
        await normal(packet)

    monkeypatch.setattr(peer, "do_AtomicReadFileRequest", dropped)
    intent = {"native_payload_sha256": sha(MoiIdentity(peer.files[3]).data)}
    recovery = []
    opts = DeviceDetailsRequest(**target)
    async with native.path._path(opts) as session:
        PropertyEvidence.pin(session, opts.router)
        await monitor.compare_file(native, session, intent, 480, recovery)
        assert len(recovery) == 1 and recovery[0]["verified"]
        with pytest.raises(ValueError):
            await monitor.compare_file(native, session, intent, 480, recovery)
    assert offsets.count(0) == 3 and len(recovery) == 1
    assert not native.storage.receipts()
