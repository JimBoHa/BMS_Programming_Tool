"""Same-session staged File 3 reads on an isolated, routed BACnet peer."""

from copy import deepcopy

import pytest
from bacpypes3.apdu import AtomicWriteFileACK, ReadPropertyACK
from bacpypes3.basetypes import DateTime, DeviceStatus, TimeStamp
from bacpypes3.constructeddata import Any
from bacpypes3.primitivedata import Date, Time, Unsigned
from bms_tool import native_valve_prefix as prefix
from bms_tool.application_store import private_write
from bms_tool.device_details import DeviceDetailsRequest
from bms_tool.moi_identity import seal, sha
from bms_tool.property_evidence import PropertyEvidence

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_order_recovery_transfer import selected_target


def reviewed(native, options, identity, stamp, data):
    return {
        "id": "a" * 32,
        "backup_id": "b" * 32,
        "payload_sha256": sha(data),
        "identity": identity,
        "connector_config": native.bacnet.config,
        "target": native.target(options),
        "change_kind": "inline-grouped-valve",
        "block_readback_confirmed": True,
        "application_transfer_confirmed": True,
        "valve_connection_confirmed": True,
        "valve_request": {"verify_missing_block": True},
        "compilation": {
            "block_readback_policy": prefix.policy(),
            "controls_outputs": True,
            "routed_valve_reads": True,
            "parallel_fan": True,
            "routed_block_pause_seconds": 0.25,
            "observation": {"last_restore_time": stamp},
        },
    }


@pytest.mark.parametrize(
    "case",
    [
        "verified",
        "bad-data",
        "moved",
        "stopped",
        "short",
        "wrong-ack",
        "second",
        "final",
        "first",
        "journal",
        "short-timeout",
        "restarted",
        "late-difference",
        "unselected",
    ],
)
async def test_one_lost_reply_never_repeats_a_write(native_link, monkeypatch, case):
    peer, _, _, native, _ = native_link
    data = bytes(range(143))
    peer.restore = True
    peer.metadata["system-status"] = DeviceStatus.downloadInProgress
    send = peer.response
    read = peer.do_ReadPropertyRequest
    write = peer.do_AtomicWriteFileRequest
    dropped = []
    stamp = TimeStamp(dateTime=DateTime(date=Date("2020-01-03"), time=Time("04:05:06")))
    native.files.block_reply_timeout = 0.3

    async def props(request):
        prop = str(request.propertyIdentifier)
        if prop == "file-size":
            value = Unsigned(len(peer.stage) - (case == "short"))
        elif prop == "backup-failure-timeout":
            value = Unsigned(20 if case == "short-timeout" else 120)
        elif prop == "last-restore-time":
            value = TimeStamp(sequenceNumber=1) if case == "restarted" and dropped else stamp
        else:
            return await read(request)
        await send(
            ReadPropertyACK(
                context=request,
                objectIdentifier=request.objectIdentifier,
                propertyIdentifier=request.propertyIdentifier,
                propertyValue=Any(value),
            )
        )

    async def staging(request):
        await write(request)
        peer.files[3] = bytes(peer.stage)
        if dropped:
            if case == "bad-data":
                peer.files[3] = b"!" + peer.files[3][1:]
            if case == "moved":
                peer.metadata["object-name"] = "Different authored device"
            if case == "stopped":
                peer.metadata["system-status"] = DeviceStatus.downloadRequired

    async def response(ack):
        if isinstance(ack, AtomicWriteFileACK):
            position = int(ack.fileStartPosition)
            drop = {"first": [0], "final": [128], "second": [32, 64]}.get(case, [32])
            if position in drop:
                if case == "wrong-ack":
                    ack.fileStartPosition = 0
                else:
                    dropped.append(position)
                    return
        return await send(ack)

    monkeypatch.setattr(peer, "do_ReadPropertyRequest", props)
    monkeypatch.setattr(peer, "do_AtomicWriteFileRequest", staging)
    monkeypatch.setattr(peer, "response", response)
    async with selected_target(native_link, True) as target:
        opts = DeviceDetailsRequest(**target)
        async with native.path._path(opts) as session:
            PropertyEvidence.pin(session, opts.router)
            identity = await native.instances._identity(session, "device,4194303")
            seen = str(await native.path._read(session, opts.device, "last-restore-time"))
            body = reviewed(native, opts, identity, seen, data)
            intent = native.storage.intent(body)
            folder = native.storage.directory / intent["backup_id"]
            folder.mkdir(mode=0o700)
            private_write(folder / "reviewed-application.bin", data)
            rid = intent["id"]
            for stage in [
                "dispatch-start-restore",
                "ack-start-restore",
                "restore-preparation-start",
                "restore-preparation-finished",
            ]:
                native.storage.event(rid, stage, {})

            def before(info, packet):
                native.storage.event(
                    rid,
                    "dispatch-application-block",
                    dict(info, invoke_id=packet.apduInvokeID, service=packet.apduService),
                )

            actual = native.files.read
            rounds = []

            async def check(*args, **kwargs):
                value = await actual(*args, **kwargs)
                rounds.append(value)
                if case == "journal":
                    native.storage.event(rid, "intervening-event", {})
                if case == "late-difference":
                    peer.files[3] = b"!" + peer.files[3][1:]
                return value

            monkeypatch.setattr(native.files, "read", check)
            probe = None if case == "unselected" else prefix.PrefixProbe(native, intent)

            async def run():
                return await native.files.write(
                    session, 3, data, chunk=32, before_send=before, paced=True, prefix_probe=probe
                )

            if case == "verified":
                result = await run()
                proof = result["block_readback"]
                assert result["all_block_acks_received"] is False and proof["ack_received"] is False
                assert rounds == [data[:64]] * 2 and proof["sha256"] == sha(data[:64])
                assert proof["offset"] == 32 and proof["length"] == 64
                ev = native.storage.receipt(rid)["events"]
                assert ev[6]["detail"]["previous_block_readback"] == proof
                assert proof["last_dispatch_sha256"] == seal(ev[5])
                assert not any("previous_block_readback" in e["detail"] for e in ev[7:])
                assert bytes(peer.stage) == data
            else:
                with pytest.raises((ValueError, TimeoutError)):
                    await run()
            walked = [item[2] for item in peer.events if item[0] == "write"]
            assert walked == {
                "first": [0],
                "second": [0, 32, 64],
                "final": [0, 32, 64, 96, 128],
                "verified": [0, 32, 64, 96, 128],
            }.get(case, [0, 32])
            if case in ("first", "wrong-ack", "final", "unselected"):
                assert not rounds


def test_matching_choice_is_mandatory():
    body = {
        "valve_request": {"verify_missing_block": True},
        "compilation": {"block_readback_policy": prefix.policy()},
    }
    prefix.confirm_option(body, True)
    prefix.confirm_option({"compilation": {}}, False)
    for key in prefix.policy():
        changed = deepcopy(body)
        del changed["compilation"]["block_readback_policy"][key]
        with pytest.raises(ValueError):
            prefix.confirm_option(changed, True)
    with pytest.raises(ValueError):
        prefix.confirm_option(body, False)
    with pytest.raises(ValueError):
        prefix.confirm_option({"compilation": {}}, True)


def stage_peer(peer, monkeypatch):
    """Expose only the received prefix during this authored restore."""
    original = peer.do_ReadPropertyRequest
    read_file = peer.do_AtomicReadFileRequest
    send = peer.response
    drops = []

    async def property_read(req):
        if not peer.restore:
            return await original(req)
        prop = str(req.propertyIdentifier)
        if prop == "file-size":
            value = Unsigned(len(peer.stage))
        elif prop == "backup-failure-timeout":
            value = Unsigned(120)
        elif prop == "system-status":
            value = DeviceStatus(DeviceStatus.downloadInProgress)
        else:
            return await original(req)
        await send(
            ReadPropertyACK(
                context=req,
                objectIdentifier=req.objectIdentifier,
                propertyIdentifier=req.propertyIdentifier,
                propertyValue=Any(value),
            )
        )

    async def read_staged(req):
        if not peer.restore:
            return await read_file(req)
        live = peer.files[3]
        peer.files[3] = bytes(peer.stage)
        try:
            return await read_file(req)
        finally:
            peer.files[3] = live

    async def lost_second(reply):
        if isinstance(reply, AtomicWriteFileACK) and reply.fileStartPosition == 384 and not drops:
            drops.append(reply.apduInvokeID)
            return
        await send(reply)

    monkeypatch.setattr(peer, "do_ReadPropertyRequest", property_read)
    monkeypatch.setattr(peer, "do_AtomicReadFileRequest", read_staged)
    monkeypatch.setattr(peer, "response", lost_second)
    return drops


@pytest.mark.parametrize("slow", [False, True])
async def test_review_to_verified_valve_with_one_missing_ack(native_link, monkeypatch, slow):
    import asyncio
    from types import SimpleNamespace

    from bacpypes3.apdu import ReadPropertyMultipleRequest
    from bms_tool import application_files

    from .test_native_combined_observation import combined_trial
    from .test_native_default_transfer import NativeRouter

    class ValveRouter(NativeRouter):
        def extra_request(self, request):
            return isinstance(request, ReadPropertyMultipleRequest)

    pauses = []

    async def sleep(delay):
        if delay == 1.25:
            pauses.append(sum(e[0] == "write" for e in native_link[0].events))
            return await asyncio.sleep(0.001)
        return await asyncio.sleep(delay)

    if slow:
        clock = SimpleNamespace(**vars(asyncio))
        clock.sleep = sleep
        monkeypatch.setattr(application_files, "asyncio", clock)
    async with selected_target(native_link, True, router=ValveRouter) as target:
        await combined_trial((*native_link[:4], target), monkeypatch, True, stage_peer, slow=slow)
    if slow:
        written = [e for e in native_link[0].events if e[0] == "write"]
        # The fixture finally restores the baseline through a third, separate
        # operation. Its blocks must retain the original spacing.
        first, valve, baseline = [i for i, e in enumerate(written) if e[2] == 0]
        assert first == 0 < valve < baseline < len(written)
        assert pauses == [*range(1, valve), *range(valve + 1, baseline)]
