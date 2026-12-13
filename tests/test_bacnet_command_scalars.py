"""Scalar preflight against actual BACnet encoders and loopback devices."""

import asyncio
import ipaddress
import json
import socket

import pytest
from bacpypes3.apdu import APDU, ConfirmedRequestPDU, SimpleAckPDU
from bacpypes3.basetypes import PriorityValue
from bacpypes3.errors import ExecutionError
from bacpypes3.local.analog import AnalogOutputObject, AnalogValueObjectCmd
from bacpypes3.local.cmd import Commandable
from bacpypes3.local.multistate import MultiStateOutputObject, MultiStateValueObject
from bacpypes3.pdu import PDU
from bacpypes3.primitivedata import Double, Null, Real, Unsigned
from bacpypes3.vendor import VendorInfo
from bms_tool.bacnet_write import write_property
from bms_tool.connections import Bacnet
from bms_tool.storage import Store

from .test_connections import application, free_udp, point


@pytest.mark.asyncio
async def test_denied_point_write_can_be_reconciled_by_read_after_restart(tmp_path, monkeypatch):
    port = free_udp()
    device = "device,4190086"
    server = application(port, 4190086)
    obj = point()
    server.add_object(obj)
    writes = track_write_packets(server)

    async def deny_write(request):
        raise ExecutionError(errorClass="property", errorCode="writeAccessDenied")

    server.do_WritePropertyRequest = deny_write
    client = Bacnet(Store(tmp_path))
    try:
        await client.connect(f"127.0.0.1:{free_udp()}")
        plan = await client.plan_write(f"127.0.0.1:{port}", "analog-value,1", 12.5, 14)
        with pytest.raises(ValueError, match="write-access-denied"):
            await client.apply_write(plan["token"])
        [command] = client.commands
        config = client.config.copy()
        client.close()
        await asyncio.sleep(0.05)
        client = Bacnet(Store(tmp_path))
        await client.connect(**config)
        with pytest.raises(ValueError, match="explicit"):
            await client.confirm_empty_slot(command, "device,4194303")
        with pytest.raises(ValueError, match="unknown-object"):
            await client.confirm_empty_slot(command, "device,4190087")
        with pytest.raises(ValueError, match="not found"):
            await client.confirm_empty_slot("absent", device)
        with monkeypatch.context() as m:

            def fail_persist():
                raise OSError("unavailable command journal")

            m.setattr(client, "_persist", fail_persist)
            with pytest.raises(OSError, match="unavailable command journal"):
                await client.confirm_empty_slot(command, device)
        assert (
            command in client.commands
            and command in json.loads(client.journal.read_text())["commands"]
        )
        result = await client.confirm_empty_slot(command, device)
        assert (result["status"], result["write_sent"], result["prior_status"]) == (
            "observed_empty",
            False,
            "pending-verification",
        )
        assert result["present_value"] == 12.5 and result["slot"] == {"type": "null", "value": None}
        assert result["device"] == device and result["object"] == "analog-value,1"
        assert len(writes) == 1 and not client.commands
        assert not json.loads(client.journal.read_text())["commands"]
        assert any(row["operation"] == "bacnet.write.slot_empty" for row in client.store.audit())
    finally:
        client.close()
        server.close()
        await asyncio.sleep(0.05)


@pytest.mark.asyncio
async def test_changed_slot_during_confirmation_keeps_ownership(tmp_path):
    port = free_udp()
    server = application(port, 4190087)
    obj = point()
    server.add_object(obj)
    writes = track_write_packets(server)
    client = Bacnet(Store(tmp_path))
    try:
        target = f"127.0.0.1:{port}"
        await client.connect(f"127.0.0.1:{free_udp()}")
        plan = await client.plan_write(target, "analog-value,1", 18.0, 14)
        command = (await client.apply_write(plan["token"]))["command"]
        with pytest.raises(ValueError, match="occupied"):
            await client.confirm_empty_slot(command, "device,4190087")
        await obj.write_property("presentValue", Null(()), priority=14)
        read = server.do_ReadPropertyRequest
        slot_reads = 0

        async def change_before_second_read(request):
            nonlocal slot_reads
            if (
                str(request.propertyIdentifier) == "priority-array"
                and request.propertyArrayIndex == 14
            ):
                slot_reads += 1
                if slot_reads == 2:
                    await obj.write_property("presentValue", Real(21.0), priority=14)
            await read(request)

        server.do_ReadPropertyRequest = change_before_second_read
        with pytest.raises(ValueError, match="occupied"):
            await client.confirm_empty_slot(command, "device,4190087")
        assert slot_reads == 2 and len(writes) == 1 and float(obj.presentValue) == 21.0
        assert (
            command in client.commands
            and command in json.loads(client.journal.read_text())["commands"]
        )
    finally:
        client.close()
        server.close()
        await asyncio.sleep(0.05)


# Authored isolated vendor descriptors exercise an explicitly known Double and
# an unsupported analog datatype. They make no claim about any real product.
_scalar_test_vendor = VendorInfo(64201)


class DoubleAnalogValue(AnalogValueObjectCmd):
    _vendor_id = 64201
    presentValue: Double
    relinquishDefault: Double

    async def write_property(self, attr, value, index=None, priority=None):
        # The library's generic PriorityValue(Double(...)) tests Real first
        # (Double derives from Real), selecting the wrong choice. Our authored
        # Double device uses the explicit native Double choice so its actual
        # wire response models a controller with a genuine Double priority.
        if getattr(attr, "attr", attr) == "presentValue" and isinstance(value, Double):
            await super(Commandable, self).write_property(
                "priorityArray",
                PriorityValue(double=value),
                priority if priority is not None else 16,
            )
        else:
            await super().write_property(attr, value, index, priority)


class UnsupportedAnalogOutput(AnalogOutputObject):
    _vendor_id = 64201
    presentValue: Unsigned
    relinquishDefault: Unsigned


class CommandableMultiStateValue(Commandable, MultiStateValueObject):
    """Use the native commandable implementation with its unsigned MSV schema."""


def output(cls=AnalogOutputObject):
    return cls(
        objectIdentifier=("analog-output", 1),
        objectName="Isolated analog output",
        presentValue=12.5 if cls is AnalogOutputObject else 1,
        units="no-units",
        outOfService=False,
        statusFlags=[0, 0, 0, 0],
    )


def multistate(kind):
    cls = MultiStateOutputObject if kind == "multi-state-output" else CommandableMultiStateValue
    return cls(
        objectIdentifier=(kind, 1),
        objectName=f"Isolated {kind}",
        presentValue=1,
        numberOfStates=3,
        outOfService=False,
        statusFlags=[0, 0, 0, 0],
    )


def track_write_packets(server):
    packets = []
    original = server.asap.confirmation

    async def wire(pdu):
        decoded = APDU.decode(PDU(bytes(pdu.pduData)))
        if isinstance(decoded, ConfirmedRequestPDU) and decoded.apduService == 15:
            packets.append(bytes(pdu.pduData))
        await original(pdu)

    server.asap.confirmation = wire
    return packets


def loopback(port):
    return f"{ipaddress.IPv4Address(socket.INADDR_LOOPBACK)}:{port}"


@pytest.mark.asyncio
@pytest.mark.parametrize("delayed", ["apply", "release", "both"])
async def test_late_command_visibility_does_not_repeat_write(tmp_path, delayed):
    port = free_udp()
    server = application(port, 4190082)
    obj = multistate("multi-state-value")
    server.add_object(obj)
    packets = track_write_packets(server)
    client = Bacnet(Store(tmp_path))
    original_read = server.do_ReadPropertyRequest
    original_write = server.do_WritePropertyRequest
    pending = []
    reads = 0

    async def acknowledge_first(request):
        nonlocal reads
        reads = 0
        stage = "apply" if len(packets) == 1 else "release"
        if delayed not in (stage, "both"):
            return await original_write(request)
        pending.append(request)
        await server.response(SimpleAckPDU(context=request))

    async def propagate(request):
        nonlocal reads
        if pending and str(request.propertyIdentifier) == "priority-array":
            assert request.propertyArrayIndex == 14
            reads += 1
            if reads == 3:
                change = pending.pop()
                kind = Unsigned if len(packets) == 1 else Null
                await obj.write_property(
                    change.propertyIdentifier, change.propertyValue.cast_out(kind), priority=14
                )
        await original_read(request)

    server.do_WritePropertyRequest = acknowledge_first
    server.do_ReadPropertyRequest = propagate
    try:
        await client.connect(loopback(free_udp()))
        plan = await client.plan_write(loopback(port), "multi-state-value,1", 2, 14)
        result = await client.apply_write(plan["token"])
        assert result["slot"] == {"type": "unsigned", "value": 2}
        assert result["present_value"] == 2 and len(packets) == 1 and not pending
        assert client.commands[result["command"]]["status"] == "active"
        released = await client.release(result["command"])
        assert released["released"] and released["present_value"] == 1
        assert not client.commands and not pending and len(packets) == 2
    finally:
        client.close()
        server.close()
        await asyncio.sleep(0.05)


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["confirm", "release"])
async def test_late_command_after_two_empty_reads_keeps_ownership(tmp_path, operation):
    port = free_udp()
    server = application(port, 4190082)
    obj = point()
    server.add_object(obj)
    client = Bacnet(Store(tmp_path))
    packets = track_write_packets(server)
    read = server.do_ReadPropertyRequest
    slot_reads = 0

    async def missing_confirmation(request):
        raise ExecutionError(errorClass="property", errorCode="writeAccessDenied")

    async def later_occupant(request):
        nonlocal slot_reads
        if str(request.propertyIdentifier) == "priority-array" and request.propertyArrayIndex == 14:
            slot_reads += 1
            if slot_reads == 3:
                await obj.write_property("presentValue", Real(17.0), priority=14)
        await read(request)

    try:
        await client.connect(loopback(free_udp()))
        plan = await client.plan_write(loopback(port), "analog-value,1", 17.0, 14)
        server.do_WritePropertyRequest = missing_confirmation
        with pytest.raises(ValueError, match="write-access-denied"):
            await client.apply_write(plan["token"])
        [command] = client.commands
        server.do_ReadPropertyRequest = later_occupant
        with pytest.raises(ValueError, match="occupied"):
            if operation == "confirm":
                await client.confirm_empty_slot(command, "device,4190082")
            else:
                await client.release(command)
        assert len(packets) == 1 and slot_reads == 3
        assert (
            command in client.commands
            and command in json.loads(client.journal.read_text())["commands"]
        )
    finally:
        client.close()
        server.close()
        await asyncio.sleep(0.05)


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["cancel", "timeout", "other", "empty"])
async def test_unsettled_slot_retains_claim_without_duplicate_write(tmp_path, monkeypatch, outcome):
    from bms_tool import connections

    port = free_udp()
    server = application(port, 4190082)
    obj = point()
    server.add_object(obj)
    client = Bacnet(Store(tmp_path))
    packets = track_write_packets(server)
    read = server.do_ReadPropertyRequest
    entered = asyncio.Event()
    slot_reads = 0

    async def ack_only(request):
        await server.response(SimpleAckPDU(context=request))

    async def observe(request):
        nonlocal slot_reads
        if packets and str(request.propertyIdentifier) == "priority-array":
            slot_reads += 1
            if slot_reads == 2 and outcome == "other":
                await obj.write_property("presentValue", Real(22.0), priority=14)
            entered.set()
        await read(request)

    server.do_WritePropertyRequest = ack_only
    server.do_ReadPropertyRequest = observe
    try:
        await client.connect(loopback(free_udp()))
        plan = await client.plan_write(loopback(port), "analog-value,1", 17.0, 14)
        if outcome == "empty":
            monkeypatch.setattr(connections, "_SLOT_DELAYS", (0.01, 0.01))
        if outcome == "timeout":
            original = client._read

            async def timeout_after_ack(*args):
                if entered.is_set():
                    raise TimeoutError
                return await original(*args)

            monkeypatch.setattr(client, "_read", timeout_after_ack)
        task = asyncio.create_task(client.apply_write(plan["token"]))
        if outcome == "cancel":
            await asyncio.wait_for(entered.wait(), 2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            message = "timed out" if outcome == "timeout" else "readback differs"
            with pytest.raises(ValueError, match=message):
                await task
        [command] = client.commands
        assert len(packets) == 1
        assert command in json.loads(client.journal.read_text())["commands"]
        assert client.commands[command]["status"] == "pending-verification"
        if outcome == "other":
            assert slot_reads == 2 and obj.presentValue == 22.0
            with pytest.raises(ValueError, match="cannot establish ownership"):
                await client.release(command)
        elif outcome == "empty":
            assert slot_reads == 3
            receipt = await client.release(command)
            assert receipt["released"] and not receipt["write_sent"] and not client.commands
        assert len(packets) == 1
    finally:
        client.close()
        server.close()
        await asyncio.sleep(0.05)


@pytest.mark.asyncio
async def test_release_journal_failure_keeps_claim_after_confirmed_clear(tmp_path, monkeypatch):
    port = free_udp()
    server = application(port, 4190082)
    server.add_object(point())
    client = Bacnet(Store(tmp_path))
    packets = track_write_packets(server)
    try:
        await client.connect(loopback(free_udp()))
        plan = await client.plan_write(loopback(port), "analog-value,1", 17.0, 14)
        command = (await client.apply_write(plan["token"]))["command"]

        def fail():
            raise OSError("journal unavailable")

        monkeypatch.setattr(client, "_persist", fail)
        with pytest.raises(OSError, match="journal unavailable"):
            await client.release(command)
        assert command in client.commands
        assert command in json.loads(client.journal.read_text())["commands"]
        assert len(packets) == 2
    finally:
        client.close()
        server.close()
        await asyncio.sleep(0.05)


@pytest.mark.asyncio
@pytest.mark.parametrize("accepted_without_ack", [False, True])
async def test_real32_wire_value_survives_verified_or_uncertain_restart_recovery(
    tmp_path, accepted_without_ack
):
    port = free_udp()
    server = application(port, 4190081)
    obj = point()
    server.add_object(obj)
    client = Bacnet(Store(tmp_path))
    accepted, acknowledge = asyncio.Event(), asyncio.Event()
    original_write = server.do_WritePropertyRequest
    task = None

    async def held_ack(request):
        value = request.propertyValue.cast_out(obj.get_property_type(request.propertyIdentifier))
        await obj.write_property(request.propertyIdentifier, value, priority=request.priority)
        accepted.set()
        await acknowledge.wait()
        await server.response(SimpleAckPDU(context=request))

    try:
        await client.connect(f"127.0.0.1:{free_udp()}")
        target = f"127.0.0.1:{port}"
        plan = await client.plan_write(target, "analog-value,1", 123.456789)
        # Independent IEEE754 single-precision result for 42f6e9e0, also
        # independently checked by the production native encoder/readback.
        assert plan["value"] == 123.456787109375
        assert plan["requested_value"] == 123.456789
        if accepted_without_ack:
            server.do_WritePropertyRequest = held_ack
            task = asyncio.create_task(client.apply_write(plan["token"]))
            await asyncio.wait_for(accepted.wait(), 2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            [command] = client.commands
            assert "slot" not in client.commands[command]
        else:
            result = await client.apply_write(plan["token"])
            command = result["command"]
            assert result["present_value"] == result["slot"]["value"] == plan["value"]
        assert float(obj.presentValue) == plan["value"]
        saved = json.loads(client.journal.read_text())["commands"][command]
        assert saved["value"] == 123.456787109375
        assert saved["requested_value"] == 123.456789
        config = client.config.copy()
        client.close()
        acknowledge.set()
        await asyncio.sleep(0.05)
        server.do_WritePropertyRequest = original_write
        client = Bacnet(Store(tmp_path))
        await client.connect(**config)
        released = await client.release(command)
        assert released["released"] and released["present_value"] == 12.5
        assert not client.commands
    finally:
        acknowledge.set()
        if task is not None and not task.done():
            task.cancel()
        client.close()
        server.close()
        await asyncio.sleep(0.05)


@pytest.mark.asyncio
async def test_invalid_analog_and_multistate_scalars_send_zero_write_frames(tmp_path):
    port = free_udp()
    server = application(port, 4190082)
    server.add_object(point())
    server.add_object(output())
    server.add_object(multistate("multi-state-output"))
    server.add_object(multistate("multi-state-value"))
    packets = track_write_packets(server)
    client = Bacnet(Store(tmp_path))
    try:
        await client.connect(f"127.0.0.1:{free_udp()}")
        target = f"127.0.0.1:{port}"
        for kind in ("analog-value", "analog-output"):
            for value in ("123.456789", True, False, 1e40, 10**400, float("inf"), float("nan")):
                with pytest.raises(ValueError, match="Analog command"):
                    await client.plan_write(target, f"{kind},1", value)
        for kind in ("multi-state-value", "multi-state-output"):
            for value in ("1", True, False, 0, -1, 1.0, 1.5, 4, 10**400):
                with pytest.raises(ValueError, match="Multistate command"):
                    await client.plan_write(target, f"{kind},1", value)
        await asyncio.sleep(0.05)
        assert not packets and not client.plans and not client.commands
    finally:
        client.close()
        server.close()
        await asyncio.sleep(0.05)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["multi-state-output", "multi-state-value"])
async def test_actual_multistate_positive_integer_command_and_relinquish(tmp_path, kind):
    port = free_udp()
    server = application(port, 4190083)
    server.add_object(multistate(kind))
    client = Bacnet(Store(tmp_path))
    try:
        await client.connect(f"127.0.0.1:{free_udp()}")
        plan = await client.plan_write(f"127.0.0.1:{port}", f"{kind},1", 2)
        assert type(plan["value"]) is int and plan["value"] == plan["requested_value"] == 2
        result = await client.apply_write(plan["token"])
        assert result["present_value"] == result["slot"]["value"] == 2
        assert (await client.release(result["command"]))["present_value"] == 1
    finally:
        client.close()
        server.close()
        await asyncio.sleep(0.05)


@pytest.mark.asyncio
async def test_actual_known_double_preserves_precision_and_other_analog_type_refuses(tmp_path):
    port = free_udp()
    server = application(port, 4190084)
    server.device_object.vendorIdentifier = 64201
    server.add_object(
        DoubleAnalogValue(
            objectIdentifier=("analog-value", 1),
            objectName="Authored double test point",
            presentValue=12.5,
            units="no-units",
            outOfService=False,
            statusFlags=[0, 0, 0, 0],
        )
    )
    server.add_object(output(UnsupportedAnalogOutput))
    packets = track_write_packets(server)
    client = Bacnet(Store(tmp_path))
    try:
        await client.connect(f"127.0.0.1:{free_udp()}")
        target = f"127.0.0.1:{port}"
        devices = await client.discover(target, 4190084, 4190084)
        assert devices[0]["vendor"] == 64201
        # The pinned native Who-Is collector schedules its cache update after
        # resolving the exact-instance discovery future. Let that task finish
        # so preflight has the actual known vendor descriptor, not fallback.
        await asyncio.sleep(0)
        plan = await client.plan_write(target, "analog-value,1", 123.456789)
        assert plan["value"] == plan["requested_value"] == 123.456789
        result = await client.apply_write(plan["token"])
        assert result["slot"] == {"type": "double", "value": 123.456789}
        assert result["present_value"] == 123.456789
        assert (await client.release(result["command"]))["present_value"] == 12.5
        written = len(packets)
        with pytest.raises(ValueError, match="known Real or Double"):
            await client.plan_write(target, "analog-output,1", 2)
        assert len(packets) == written
    finally:
        client.close()
        server.close()
        await asyncio.sleep(0.05)


@pytest.mark.asyncio
async def test_adjacent_real_takeover_cannot_be_verified_or_released_as_owned(tmp_path):
    port = free_udp()
    server = application(port, 4190085)
    obj = point()
    server.add_object(obj)
    original_write = server.do_WritePropertyRequest
    packets = track_write_packets(server)
    client = Bacnet(Store(tmp_path / "owner"))
    other = Bacnet(Store(tmp_path / "other"))
    first = True
    target = f"127.0.0.1:{port}"
    intended = 123.456787109375  # Native Real 0x42f6e9e0.
    adjacent = 123.45679473876953  # Native Real 0x42f6e9e1, exactly one ULP away.

    async def takeover_before_ack(request):
        nonlocal first
        if not first:
            return await original_write(request)
        first = False
        value = request.propertyValue.cast_out(Real)
        await obj.write_property(request.propertyIdentifier, value, priority=request.priority)
        # A separate actual UDP client takes the same priority before the
        # original client's ACK/readback, rather than a mocked read result.
        await write_property(
            other.app, target, "analog-value,1", "present-value", adjacent, priority=16
        )
        await server.response(SimpleAckPDU(context=request))

    try:
        await client.connect(f"127.0.0.1:{free_udp()}")
        await other.connect(f"127.0.0.1:{free_udp()}")
        plan = await client.plan_write(target, "analog-value,1", 123.456789)
        assert plan["value"] == intended
        server.do_WritePropertyRequest = takeover_before_ack
        with pytest.raises(ValueError, match="readback differs"):
            await client.apply_write(plan["token"])
        assert float(obj.presentValue) == adjacent
        [command] = client.commands
        assert "slot" not in client.commands[command]
        assert len(packets) == 2
        with pytest.raises(ValueError, match="cannot establish ownership"):
            await client.release(command)
        assert float(obj.presentValue) == adjacent
        assert len(packets) == 2, "Refused release cannot send a null command."
        assert command in json.loads(client.journal.read_text())["commands"]
        # Test-owned recovery is explicit: the second client clears its slot,
        # then the first can retire its retained uncertain ownership record.
        await write_property(
            other.app, target, "analog-value,1", "present-value", Null(()), priority=16
        )
        assert (await client.release(command))["released"]
        assert float(obj.presentValue) == 12.5 and not client.commands
    finally:
        client.close()
        other.close()
        server.close()
        await asyncio.sleep(0.05)
