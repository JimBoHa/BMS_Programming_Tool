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
        "no-gap-policy",
        "gap-delivered",
        "gap-lost-again",
        "gap-ack-lost",
        "gap-bad-ack",
        "gap-accepted",
        "gap-changed",
        "gap-duplicate",
        "gap-journal",
        "gap-deadline",
        "gap-bad-prefix",
        "gap-second-loss",
        "progress-gap-delivered",
        "progress-gap-accepted",
        "progress-gap-duplicate",
        "progress-gap-journal",
        "progress-gap-ack-lost",
        "progress-gap-second-loss",
        "progress-gap-deadline",
        "initial-verified",
        "initial-empty",
        "initial-short",
        "initial-moved",
        "initial-stopped",
        "initial-late-difference",
        "initial-restarted",
        "initial-journal",
        "initial-second",
        "initial-wrong-ack",
        "initial-short-timeout",
        "initial-final",
        "initial-deadline",
    ],
)
async def test_one_lost_reply_never_repeats_a_write(native_link, monkeypatch, case):
    initial = case.startswith("initial-")
    case = case.removeprefix("initial-")
    progress = initial or case.startswith("progress-")
    case = case.removeprefix("progress-")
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
    deliver = case.startswith("gap-")
    requests = []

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
        pos = int(request.accessMethod.streamAccess.fileStartPosition)
        requests.append((pos, request.apduInvokeID))
        if initial and case == "empty" and pos == 0:
            return
        if (deliver and case != "gap-accepted") or case == "no-gap-policy":
            if pos == 32 and (not dropped or case == "gap-lost-again"):
                dropped.append(pos)
                if case == "gap-bad-prefix":
                    peer.files[3] = b"!" + peer.files[3][1:]
                return
            if case == "gap-second-loss" and pos == 64:
                return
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
            if initial:
                drop = {"final": [128], "second": [0, 32]}.get(case, [0])
            if deliver and case != "gap-accepted":
                if case == "gap-ack-lost" and position == 32:
                    return
                if case == "gap-bad-ack" and position == 32:
                    ack.fileStartPosition = 0
                return await send(ack)
            if position in drop:
                if case == "wrong-ack":
                    ack.fileStartPosition = 32 if initial else 0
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
            if deliver:
                body["absent_block_confirmed"] = True
                body["slow_routed_confirmed"] = True
                body["valve_request"].update(deliver_absent_block=True, slow_routed_transfer=True)
                body["compilation"].update(
                    routed_block_pause_seconds=1.25, block_readback_policy=prefix.policy(True)
                )
            if case == "gap-deadline":
                monkeypatch.setattr(prefix, "DELIVERY_SECONDS", 0.01)
                body["compilation"]["block_readback_policy"] = prefix.policy(True)
            if progress:
                body["prefix_progress_confirmed"] = True
                body["valve_request"]["check_prefix_progress"] = True
                body["compilation"]["block_readback_policy"] = prefix.policy(True, True)
            if initial:
                if case == "deadline":
                    monkeypatch.setattr(prefix, "DELIVERY_SECONDS", 0.01)
                body.update(
                    absent_block_confirmed=True,
                    slow_routed_confirmed=True,
                    first_block_confirmed=True,
                )
                body["valve_request"].update(
                    deliver_absent_block=True, slow_routed_transfer=True, verify_first_block=True
                )
                body["compilation"].update(
                    routed_block_pause_seconds=1.25,
                    block_readback_policy=prefix.policy(True, True, True),
                )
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
                if case in ("journal", "gap-journal"):
                    native.storage.event(rid, "intervening-event", {})
                if case == "gap-changed":
                    peer.stage.extend(data[32:64])
                    peer.files[3] = bytes(peer.stage)
                if case == "gap-duplicate":
                    peer.files[3] = b"!" + peer.files[3][1:]
                if case == "late-difference":
                    peer.files[3] = b"!" + peer.files[3][1:]
                return value

            monkeypatch.setattr(native.files, "read", check)
            probe = None if case == "unselected" else prefix.PrefixProbe(native, intent)

            async def run():
                return await native.files.write(
                    session,
                    3,
                    data,
                    chunk=32,
                    before_send=before,
                    paced=True,
                    prefix_probe=probe,
                    slow_routed=deliver or initial,
                )

            if initial:
                if case == "verified":
                    result = await run()
                    assert bytes(peer.stage) == data and rounds == [data[:32]] * 2
                    evidence = result["block_readback"]
                    assert not result["all_block_acks_received"]
                    assert evidence["profile"] == prefix.FIRST_PROFILE
                    assert evidence["offset"] == 0 and evidence["length"] == 32
                    assert evidence["sha256"] == sha(data[:32]) and not evidence["absent"]
                    events = native.storage.receipt(rid)["events"]
                    assert events[5]["detail"]["previous_block_readback"] == evidence
                    assert evidence["last_dispatch_sha256"] == seal(events[4])
                else:
                    with pytest.raises((ValueError, TimeoutError)):
                        await run()
                assert [pos for pos, _ in requests] == {
                    "verified": [0, 32, 64, 96, 128],
                    "final": [0, 32, 64, 96, 128],
                    "second": [0, 32],
                }.get(case, [0])
                if case in (
                    "empty",
                    "wrong-ack",
                    "final",
                    "short",
                    "moved",
                    "stopped",
                    "restarted",
                ):
                    assert rounds == []
                return
            if deliver or case == "no-gap-policy":
                from bms_tool.native_interrupted_restore import prefix_layout

                if case in ("gap-delivered", "gap-accepted"):
                    result = await run()
                    assert data == bytes(peer.stage)
                    gap = case == "gap-delivered"
                    expected = data[: 32 if gap else 64]
                    assert rounds == [expected] * 2
                    assert result["block_readback"]["absent"] is gap
                    if progress:
                        assert result["block_readback"]["profile"] == prefix.PROGRESS_PROFILE
                    assert result["block_readback"]["sha256"] == sha(expected)
                    assert not result["all_block_acks_received"]
                else:
                    with pytest.raises((ValueError, TimeoutError)):
                        await run()
                offsets = {
                    "gap-delivered": [0, 32, 32, 64, 96, 128],
                    "gap-accepted": [0, 32, 64, 96, 128],
                    "gap-ack-lost": [0, 32, 32],
                    "gap-bad-ack": [0, 32, 32],
                    "gap-lost-again": [0, 32, 32],
                    "gap-second-loss": [0, 32, 32, 64],
                }.get(case, [0, 32])
                assert [r[0] for r in requests] == offsets
                ev = native.storage.receipt(rid)["events"]
                if offsets.count(32) == 2:
                    assert requests[1][1] != requests[2][1]
                    assert prefix_layout(native, intent, ev[:7], data) == (32, {32, 64})
                    proof = ev[6]["detail"]["absent_block_readback"]
                    assert proof["last_dispatch_sha256"] == seal(ev[5])
                    if len(offsets) > 3:
                        assert prefix_layout(native, intent, ev[:8], data) == (32, {64, 96})
                    for k in proof:
                        bad = deepcopy(ev[:7])
                        del bad[6]["detail"]["absent_block_readback"][k]
                        with pytest.raises(ValueError):
                            prefix_layout(native, intent, bad, data)
                    with pytest.raises(ValueError):
                        prefix_layout(native, intent, ev[:7] + [ev[6]], data)
                return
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


@pytest.mark.parametrize(
    "case",
    ["match", "timeout", "total-deadline", "journal", "size-change", "early-eof", "corrupt"],
)
async def test_prefix_progress_bounds_each_read_and_entire_operation(monkeypatch, case):
    from types import SimpleNamespace

    # Two full reads take more than the legacy allowance on a slow route.
    # Advance a local monotonic clock only. No wall-clock timing assumptions.
    now = 0
    size = prefix.CHECK_BYTES * 4 + 384
    image = bytes(range(256)) * (size // 256 + 3)
    source = image[:size]
    record = {"intent": {"id": "fixture"}}
    states = []
    passes = []

    class Limit:
        def __init__(self, end):
            self.end = end

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def when(self):
            return self.end

        def reschedule(self, end):
            assert now < self.end and end <= prefix.MAX_PROGRESS_SECONDS
            self.end = end

    async def state(session, allowed):
        states.append(now)
        if case == "size-change" and len(states) == 2:
            assert allowed == (size,)
            raise ValueError("Staged size changed")
        assert size in allowed
        return size

    async def read(session, file_id, *, chunk, check_progress):
        nonlocal now
        assert file_id == 3 and chunk == 384
        passes.append(now)
        for pos in range(0, size, chunk):
            now += 1.25 if case == "total-deadline" else 0.75
            if case == "timeout" and not pos:
                now += 90
            block = source[pos : pos + chunk]
            if case == "corrupt" and len(passes) > 1 and not pos:
                block = b"!" + block[1:]
            await check_progress(pos, block, case == "early-eof" or pos + chunk == size)
        return source

    loop = SimpleNamespace(time=lambda: now)
    clock = SimpleNamespace(get_running_loop=lambda: loop, timeout_at=Limit)
    monkeypatch.setattr(prefix, "asyncio", clock)
    storage = SimpleNamespace(receipt=lambda rid: {} if case == "journal" and now > 0 else record)
    native = SimpleNamespace(storage=storage, files=SimpleNamespace(read=read))
    probe = SimpleNamespace(native=native, state=state, intent=record["intent"])
    run = prefix.PrefixProbe.checked_reads(probe, {}, image, size - 384, 384, 0, record)
    if case == "match":
        length, seen, deadline = await run
        assert length == size and seen == source
        assert len(passes) == 2 and len(states) == 11
        assert prefix.DELIVERY_SECONDS < now < deadline <= prefix.MAX_PROGRESS_SECONDS
    else:
        error = TimeoutError if case in ("timeout", "total-deadline") else ValueError
        with pytest.raises(error):
            await run


def test_extended_read_requires_its_own_review_and_confirmation():
    body = {
        "valve_request": {
            "verify_missing_block": True,
            "slow_routed_transfer": True,
            "deliver_absent_block": True,
            "check_prefix_progress": True,
        },
        "compilation": {"block_readback_policy": prefix.policy(True, True)},
    }
    prefix.confirm_option(body, True, True, True)
    for delivery, progress in [(False, True), (True, False), (True, 1)]:
        with pytest.raises(ValueError, match="block readback policy"):
            prefix.confirm_option(body, True, delivery, progress)
    body["compilation"]["block_readback_policy"] = prefix.policy(True)
    with pytest.raises(ValueError, match="block readback policy"):
        prefix.confirm_option(body, True, True, True)
    with pytest.raises(ValueError):
        prefix.policy(False, True)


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


def test_absent_block_requires_both_choices_and_independent_confirmation():
    body = {
        "valve_request": dict(
            verify_missing_block=True, deliver_absent_block=True, slow_routed_transfer=True
        ),
        "compilation": {"block_readback_policy": prefix.policy(True)},
    }
    prefix.confirm_option(body, True, True)
    for confirmed, deliver in ((True, False), (False, True), (False, False)):
        with pytest.raises(ValueError, match="readback policy"):
            prefix.confirm_option(body, confirmed, deliver)
    for k, v in body.items():
        for key in v:
            changed = deepcopy(body)
            del changed[k][key]
            with pytest.raises(ValueError, match="readback policy"):
                prefix.confirm_option(changed, True, True)
    body["compilation"]["block_readback_policy"] = prefix.policy()
    with pytest.raises(ValueError, match="readback policy"):
        prefix.confirm_option(body, True, True)


def stage_peer(peer, monkeypatch, *, absent=False, first=False):
    """Expose only the received prefix during this authored restore."""
    original = peer.do_ReadPropertyRequest
    read_file = peer.do_AtomicReadFileRequest
    send = peer.response
    drops = []
    original_write = peer.do_AtomicWriteFileRequest

    async def staged_write(req):
        if absent and int(req.accessMethod.streamAccess.fileStartPosition) == 384 and not drops:
            drops.append(req.apduInvokeID)
            return
        await original_write(req)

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
        if (
            isinstance(reply, AtomicWriteFileACK)
            and reply.fileStartPosition == (0 if first else 384)
            and not drops
        ):
            drops.append(reply.apduInvokeID)
            return
        await send(reply)

    monkeypatch.setattr(peer, "do_ReadPropertyRequest", property_read)
    monkeypatch.setattr(peer, "do_AtomicWriteFileRequest", staged_write)
    monkeypatch.setattr(peer, "do_AtomicReadFileRequest", read_staged)
    monkeypatch.setattr(peer, "response", lost_second)
    return drops


@pytest.mark.parametrize(
    ("slow", "deliver", "progress", "check_first"),
    [
        (False, False, False, False),
        (True, False, False, False),
        (True, True, False, False),
        (True, True, True, False),
        (True, True, True, True),
    ],
    ids=["False-False", "True-False", "True-True", "checked-progress", "first-block"],
)
async def test_review_to_verified_valve_with_one_missing_ack(
    native_link, monkeypatch, slow, deliver, progress, check_first
):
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
        await combined_trial(
            (*native_link[:4], target),
            monkeypatch,
            True,
            lambda p, m: stage_peer(p, m, absent=deliver and not check_first, first=check_first),
            check_first=check_first,
            slow=slow,
            deliver=deliver,
            progress=progress,
        )
    if slow:
        written = [e for e in native_link[0].events if e[0] == "write"]
        # The fixture finally restores the baseline through a third, separate
        # operation. Its blocks must retain the original spacing.
        first, valve, baseline = [i for i, e in enumerate(written) if e[2] == 0]
        assert first == 0 < valve < baseline < len(written)
        assert pauses == [*range(1, valve), *range(valve + 1, baseline)]


def test_first_block_is_a_separate_review_and_confirmation():
    body = {
        "valve_request": dict(
            verify_missing_block=True,
            slow_routed_transfer=True,
            deliver_absent_block=True,
            check_prefix_progress=True,
            verify_first_block=True,
        ),
        "compilation": {"block_readback_policy": prefix.policy(True, True, True)},
    }
    prefix.confirm_option(body, True, True, True, True)
    for args in ((True, True, True, False), (True, True, True, 1), (True, True, False, True)):
        with pytest.raises(ValueError):
            prefix.confirm_option(body, *args)
    for key in prefix.policy(True, True, True):
        changed = deepcopy(body)
        del changed["compilation"]["block_readback_policy"][key]
        with pytest.raises(ValueError):
            prefix.confirm_option(changed, True, True, True, True)
    with pytest.raises(ValueError):
        prefix.policy(True, False, True)
