"""Exercise standard fallback writes against an authored ordinary and routed BACnet peer."""

import asyncio
import struct
from contextlib import asynccontextmanager

import pytest
from bacpypes3.apdu import APDU, APCISequence, ReadPropertyMultipleRequest, WritePropertyRequest
from bacpypes3.pdu import PDU
from bacpypes3.primitivedata import Unsigned
from bms_tool.connections import Bacnet
from bms_tool.device_details import DeviceDetails
from bms_tool.point_fallback import FallbackReceipt, FallbackReview, FallbackTarget, PointFallbacks
from bms_tool.storage import Store

from .test_connections import free_udp
from .test_schedule_inventory import SchedulePeer, text, unsigned
from .test_schedule_inventory import oid as raw_oid


class FallbackPeer(SchedulePeer):
    def __init__(self, routed):
        super().__init__(routed=routed)
        self.labels = ["Automatic", "Low load", "Maintenance"]
        self.fallback = 1
        self.command = 3
        self.writes = []
        self.response = "ack"
        self.object_list = [(8, 42), (19, 11)]

    def value(self, obj, prop, index):
        if prop == "object-list" and index is None:
            return b"".join(b"\xc4" + raw_oid(*v) for v in self.object_list)
        if prop == "object-type":
            return bytes((0x91, int(obj[0])))
        if prop == "vendor-name" or prop == "application-software-version":
            return text("Fixture")
        if prop == "system-status":
            return b"\x91\x00"
        if prop in ("protocol-version", "protocol-revision", "max-apdu-length-accepted"):
            return unsigned(
                1 if prop == "protocol-version" else 12 if prop == "protocol-revision" else 480
            )
        if prop == "state-text":
            return b"".join(text(label) for label in self.labels)
        if prop == "number-of-states":
            return unsigned(len(self.labels))
        if prop == "present-value":
            return unsigned(self.command or self.fallback)
        if prop == "relinquish-default":
            return unsigned(self.fallback)
        if prop == "priority-array":
            return bytes(14) + (unsigned(self.command) if self.command else b"\x00") + b"\x00"
        if prop == "vendor-identifier":
            return unsigned(52)
        if prop in ("model-name", "firmware-revision"):
            return text("Fixture" if prop == "model-name" else "2.0")
        if prop == "out-of-service":
            return b"\x10"
        if prop == "reliability":
            return b"\x91\x00"
        if prop == "status-flags":
            return b"\x82\x04\x00"
        return super().value(obj, prop, index)

    async def reply(self, data, source):
        packet = data[4:]
        payload = packet[7:] if self.routed else packet[2:]
        request = APCISequence.decode(APDU.decode(PDU(payload)))
        if isinstance(request, ReadPropertyMultipleRequest):
            npdu = b"\x01\x08\x0b\xb9\x01\x07" if self.routed else b"\x01\x00"
            msg = npdu + bytes((0x60, request.apduInvokeID, 9))
            self.transport.sendto(b"\x81\x0a" + struct.pack(">H", len(msg) + 4) + msg, source)
            return
        if not isinstance(request, WritePropertyRequest):
            return await super().reply(data, source)
        self.writes.append(
            (
                str(request.objectIdentifier),
                str(request.propertyIdentifier),
                request.propertyValue.cast_out(Unsigned),
                request.priority,
                request.propertyArrayIndex,
            )
        )
        if self.response != "reject":
            self.fallback = int(request.propertyValue.cast_out(Unsigned))
        if self.response == "schedule-changed":
            self.command = 1
        if self.response == "silent":
            return
        npdu = b"\x01\x08\x0b\xb9\x01\x07" if self.routed else b"\x01\x00"
        if self.response == "reject":
            apdu = bytes([0x50, request.apduInvokeID, 15, 0x91, 2, 0x91, 40])
        else:
            apdu = bytes([0x20, request.apduInvokeID, 15])
        wire = npdu + apdu
        self.transport.sendto(b"\x81\x0a" + struct.pack(">H", 4 + len(wire)) + wire, source)


@asynccontextmanager
async def connected(tmp_path, routed=False):
    peer = FallbackPeer(routed)
    await asyncio.get_running_loop().create_datagram_endpoint(
        lambda: peer, local_addr=("127.0.0.1", 0)
    )
    store = Store(tmp_path)
    bacnet = Bacnet(store)
    await bacnet.connect(
        f"127.0.0.1:{free_udp()}", **({"router": peer.endpoint, "dnet": 3001} if routed else {})
    )
    details = DeviceDetails(bacnet, store, timeout=0.5, request_gap=0)
    service = PointFallbacks(details, store)
    target = FallbackTarget(
        address="3001:7" if routed else peer.endpoint,
        device="device,42",
        router=peer.endpoint if routed else None,
        dnet=3001 if routed else None,
        object_id="multi-state-value,11",
    )
    try:
        yield peer, service, target
        assert not peer.errors
    finally:
        bacnet.close()
        peer.close()
        await asyncio.sleep(0.03)


async def review(service, target):
    original = await service.inspect(target)
    change = await service.review(
        FallbackReview(**target.model_dump(), expected_snapshot=original["snapshot"], state=2)
    )
    return FallbackReceipt(**target.model_dump(), receipt_id=change["id"])


@pytest.mark.asyncio
@pytest.mark.parametrize("routed", [False, True])
async def test_fallback_changes_without_taking_or_clearing_priority(tmp_path, routed):
    async with connected(tmp_path, routed) as (peer, service, target):
        receipt = await review(service, target)
        assert not peer.writes
        actual = await service.apply(receipt)
        assert actual["status"] == "verified"
        assert actual["before"]["default"] == 1 and actual["after"]["default"] == 2
        assert actual["after"]["value"] == 3 and actual["after"]["commands"] == [None] * 14 + [
            3,
            None,
        ]
        assert peer.writes == [("multi-state-value,11", "relinquish-default", 2, None, None)]
        assert service.history(target)[0] == actual
        with pytest.raises(ValueError, match="consumed"):
            await service.apply(receipt)


@pytest.mark.asyncio
async def test_stale_priority_and_invalid_states_send_nothing(tmp_path):
    async with connected(tmp_path) as (peer, service, target):
        r = await review(service, target)
        peer.command = 2
        with pytest.raises(ValueError, match="changed"):
            await service.apply(r)
        current = await service.inspect(target)
        for value in (1, 4):
            with pytest.raises(ValueError, match="different state"):
                await service.review(
                    FallbackReview(
                        **target.model_dump(), expected_snapshot=current["snapshot"], state=value
                    )
                )
        peer.labels[1] = peer.labels[0]
        with pytest.raises(ValueError, match="unique label"):
            await service.inspect(target)
        assert not peer.writes


@pytest.mark.asyncio
async def test_missing_ack_is_reconciled_after_restart_without_replay(tmp_path):
    async with connected(tmp_path) as (peer, service, target):
        r = await review(service, target)
        peer.response = "silent"
        first = await service.apply(r)
        assert first["status"] == "uncertain"
        assert first["error"] and not first["error_is_historical"]
        restarted = PointFallbacks(service.path, service.store)
        seen = await restarted.verify(r)
        assert seen["status"] == "requested-value-observed" and seen["after"]["default"] == 2
        assert seen["error_is_historical"] and seen["error"] == first["error"]
        assert len(peer.writes) == 1


@pytest.mark.asyncio
async def test_confirmed_write_retains_an_earlier_readback_failure(tmp_path, monkeypatch):
    async with connected(tmp_path) as (peer, service, target):
        receipt = await review(service, target)
        original_snapshot = service.snapshot

        async def interrupted_after_write(session, options):
            if peer.writes:
                raise TimeoutError("Initial readback timed out")
            return await original_snapshot(session, options)

        monkeypatch.setattr(service, "snapshot", interrupted_after_write)
        interrupted = await service.apply(receipt)
        assert interrupted["acknowledged"] and interrupted["status"] == "uncertain"
        assert not interrupted["error_is_historical"]

        reopened = PointFallbacks(service.path, service.store)
        checked = await reopened.verify(receipt)
        assert checked["status"] == "verified" and checked["command_slots_preserved"]
        assert checked["error_is_historical"] and checked["error"] == interrupted["error"]
        assert reopened.history(target) == [checked]
        assert await reopened.verify(receipt) == checked
        assert len(peer.writes) == 1


@pytest.mark.asyncio
async def test_device_rejection_and_expired_review(tmp_path):
    async with connected(tmp_path) as (peer, service, target):
        r = await review(service, target)
        with pytest.raises(ValueError, match="expired"):
            await PointFallbacks(service.path, service.store).apply(r)
        r = await review(service, target)
        peer.response = "reject"
        result = await service.apply(r)
        assert (
            result["status"] == "rejected" and result["error"] and not result["error_is_historical"]
        )
        assert peer.fallback == 1 and len(peer.writes) == 1


@pytest.mark.asyncio
async def test_clear_priorities_follow_the_new_fallback_and_can_be_reversed(tmp_path):
    async with connected(tmp_path) as (peer, service, target):
        peer.command = None
        receipt = await review(service, target)
        applied = await service.apply(receipt)
        assert applied["command_slots_preserved"]
        assert applied["after"]["value"] == 2 and applied["after"]["commands"] == [None] * 16
        observed = await service.inspect(target)
        reverse = await service.review(
            FallbackReview(**target.model_dump(), expected_snapshot=observed["snapshot"], state=1)
        )
        restored = await service.apply(
            FallbackReceipt(**target.model_dump(), receipt_id=reverse["id"])
        )
        assert restored["after"]["default"] == restored["after"]["value"] == 1
        assert restored["after"]["commands"] == [None] * 16 and len(peer.writes) == 2


@pytest.mark.asyncio
async def test_external_priority_change_during_write_is_reported(tmp_path):
    async with connected(tmp_path) as (peer, service, target):
        receipt = await review(service, target)
        peer.response = "schedule-changed"
        result = await service.apply(receipt)
        assert result["status"] == "requested-value-observed-priorities-changed"
        assert result["acknowledged"] and not result["command_slots_preserved"]
        assert result["after"]["value"] == 1 and len(peer.writes) == 1


@pytest.mark.asyncio
async def test_repeated_apply_calls_share_a_single_write(tmp_path):
    async with connected(tmp_path) as (peer, service, target):
        receipt = await review(service, target)
        outcomes = await asyncio.gather(
            service.apply(receipt), service.apply(receipt), return_exceptions=True
        )
        assert [v["status"] for v in outcomes if isinstance(v, dict)] == ["verified"]
        assert sum(isinstance(v, ValueError) for v in outcomes) == 1
        assert len(peer.writes) == 1


def test_field_actions_require_a_local_token_and_concrete_multistate_target(tmp_path):
    from bms_tool.app import create_app
    from fastapi.testclient import TestClient

    with TestClient(create_app(tmp_path)) as client:
        for action in ("read", "review", "apply", "verify", "history"):
            path = "/api/bacnet/point-default/" + action
            assert client.post(path, json={}).status_code == 403
        headers = {"X-Studio-Token": client.get("/api/session").json()["token"]}
        for oid in ("analog-value,1", "multi-state-value,4194303", "garbled"):
            invalid = dict(address="127.0.0.1", device="device,42", object_id=oid)
            assert (
                client.post(
                    "/api/bacnet/point-default/read", headers=headers, json=invalid
                ).status_code
                == 422
            )


async def serve_browser_peer():
    peer = FallbackPeer(routed=False)
    await asyncio.get_running_loop().create_datagram_endpoint(
        lambda: peer, local_addr=("127.0.0.1", 0)
    )
    try:
        print(peer.endpoint, flush=True)
        await asyncio.Event().wait()
    finally:
        peer.close()


if __name__ == "__main__":
    asyncio.run(serve_browser_peer())
