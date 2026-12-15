"""Only repeat a missed elapsed-counter property, with isolated BACnet peers."""

import asyncio
import copy
import struct

import pytest
from bacpypes3.apdu import AbortPDU, AbortReason, ComplexAckPDU
from bms_tool import device_details as details
from bms_tool.native_counter_readback import counter_reads

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_counter_readback import elapsed_peer
from .test_native_snapshot_restore import (
    apply_request,
    consume_historical_storage,
    mutations,
    real_slot,
    saved_request,
    with_counter,
)


async def drop_reply(peer, patch, normal, packet):
    # Let the authored server finish its transaction, omitting only the reply.
    forward = peer.asap.request
    removed = []

    async def discard(reply):
        if isinstance(reply, ComplexAckPDU) and reply.apduInvokeID == packet.apduInvokeID:
            removed.append(reply.apduInvokeID)
            return
        await forward(reply)

    with patch.context() as local:
        local.setattr(peer.asap, "request", discard)
        await normal(packet)
    assert removed == [packet.apduInvokeID]


@pytest.mark.parametrize("mode", ["once", "twice", "abort", "changed", "two-fields", "exhausted"])
async def test_elapsed_reply_lost_after_backup(native_link, monkeypatch, mode):
    peer, _, _, native, target = native_link
    original = with_counter(object_type=5, pid=33, label="Timer input")
    peer.files = copy.deepcopy(original)
    cap = await native.capture(**target, operation_id="capture-timer-transport")
    old, _ = native.storage.load(cap["id"])
    real_slot(peer.files, 4, struct.pack(">f", 22.5))
    consume_historical_storage(peer, original)
    elapsed_peer(peer, "changed" if mode == "changed" else "match")
    normal = peer.do_ReadPropertyRequest
    seen = {}

    async def read(req):
        if tuple(map(int, req.objectIdentifier)) != (5, 77):
            return await normal(req)
        key = int(req.propertyIdentifier)
        calls = seen.setdefault(key, [])
        calls.append(req.apduInvokeID)
        lose = {75, 77, 81} if mode == "exhausted" else {33, 77} if mode == "two-fields" else {33}
        if key in lose and len(calls) == 1 and mode == "abort":
            return await peer.response(
                AbortPDU(True, req.apduInvokeID, AbortReason.noResponse, context=req)
            )
        if key in lose and len(calls) <= (2 if mode == "twice" else 1):
            return await drop_reply(peer, monkeypatch, normal, req)
        return await normal(req)

    monkeypatch.setattr(peer, "do_ReadPropertyRequest", read)
    plan = await native.preview_snapshot_restore(
        **target, **saved_request(old), operation_id="review-timer-transport"
    )
    result = await native.apply_snapshot_restore(**apply_request(plan))
    outcome = result["result"]
    assert result["pending"] and outcome["status"] == "unknown"
    evidence = outcome["counter_readback"]
    assert not evidence["saved_counter_verified"] and not evidence["writes"]
    assert mutations(peer).count(("state", "start-restore")) == 1
    assert mutations(peer).count(("state", "end-restore")) == 1
    assert native.storage.receipt(result["intent"]["id"]) == result
    if mode == "abort":
        assert "elapsed_read_recovery" not in outcome and len(seen[33]) == 1
    else:
        recovery = outcome["elapsed_read_recovery"]
        assert recovery["maximum_extra_reads"] == 2
        attempts = recovery["attempts"]
        expected = {"two-fields": [77, 33], "exhausted": [75, 77]}.get(mode, [33])
        assert [a["property"] for a in attempts] == expected
        for record in attempts:
            calls = seen[record["property"]]
            assert len(calls) >= 2 and len(set(calls)) == len(calls)
            assert record["object"] == "binary-value,77" and record["at"]
            assert record["received"] == (mode != "twice")
    if mode in ("once", "two-fields"):
        assert len(seen[33]) == 3 and evidence["status"] == "live_matches_application"
        assert evidence["live_seconds"] == 7 and evidence["saved_seconds"] == 0
    else:
        assert evidence["status"] == "unconfirmed" and "live_seconds" not in evidence
    if mode == "exhausted":
        assert len(seen[81]) == 1


@pytest.mark.parametrize(
    "mode",
    ["once", "twice", "route", "changed", "cancel", "other", "index", "outside", "exhausted"],
)
async def test_only_scoped_identity_reads(monkeypatch, mode):
    path = details.DeviceDetails(None, None, timeout=0.1, request_gap=0)
    monkeypatch.setattr(path, "_guard", lambda s: None)
    calls = []
    audit = [{}, {}] if mode == "exhausted" else []
    native = type("Native", (), dict(path=path, input_atomic=None))()
    session = dict(app=object(), target=object(), last_request=0)

    async def receive(app, target, obj, prop, index):
        calls.append((obj, prop, index))
        if mode == "route":
            session["ignored_router_packets"] = 1
        if mode == "changed":
            raise ValueError("Changed identity")
        if mode == "cancel":
            raise asyncio.CancelledError
        if len(calls) == 1 or mode == "twice":
            raise TimeoutError
        return "Test equipment"

    monkeypatch.setattr(details, "read_property", receive)
    with counter_reads(native, session, "device,1", None if mode == "outside" else audit):
        op = path._read(
            session,
            "device,2" if mode == "other" else "device,1",
            "object-name",
            1 if mode == "index" else None,
        )
        if mode == "once":
            assert await op == "Test equipment"
            assert len(audit) == 1 and audit[0]["received"]
        else:
            error = {"route": ValueError, "changed": ValueError, "cancel": asyncio.CancelledError}
            with pytest.raises(error.get(mode, TimeoutError)):
                await op
    assert len(calls) == (2 if mode in ("once", "twice") else 1) and len(set(calls)) == 1
    assert path.timeout == 0.1
    assert "elapsed_identity_reads" not in session and "elapsed_probe_property" not in session
