"""A lost routed read should not discard a completed allocation check."""

import asyncio

import pytest
from bacpypes3.apdu import AbortPDU, AbortReason
from bacpypes3.primitivedata import Unsigned
from bms_tool import device_details as details
from bms_tool import native_preflight_reads as check
from bms_tool.property_evidence import PropertyEvidence

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_grouped import installed
from .test_native_observation_file import lose_file_reply
from .test_native_window_observation import install_budget_peer


@pytest.mark.parametrize("mode", ["lost", "twice", "silent", "abort", "ordinary", "route"])
async def test_atomic_preflight_udp(native_link, monkeypatch, mode):
    peer, _, _, native, target = native_link
    install_budget_peer(peer)
    normal = peer.do_ReadPropertyRequest
    opts = details.DeviceDetailsRequest(**target)
    misses, invokes = [], []
    async with native.path._path(opts) as session:
        PropertyEvidence.pin(session, opts.router)

        async def handle(req):
            invokes.append(req.apduInvokeID)
            if mode == "abort":
                return await peer.response(
                    AbortPDU(True, req.apduInvokeID, AbortReason.noResponse, context=req)
                )
            if mode == "route":
                session["ignored_router_packets"] = 1
            if len(invokes) <= {"twice": 2, "silent": 3}.get(mode, 1):
                return await lose_file_reply(peer, monkeypatch, normal, req)
            return await normal(req)

        monkeypatch.setattr(peer, "do_ReadPropertyRequest", handle)
        with check.scope(session, "allocation", misses, enabled=mode != "ordinary"):
            read = native.input_atomic(session, opts.device, 1291, Unsigned)
            if mode in ("lost", "twice"):
                assert int(await read) == 3000
                assert len(misses) == (1 if mode == "lost" else 2)
                assert all(m["property"] == 1291 and m["object"] == opts.device for m in misses)
            else:
                with pytest.raises((TimeoutError, ValueError)) as caught:
                    await read
                if mode == "silent":
                    assert "allocation" in str(caught.value) and "1291" in str(caught.value)
                assert len(invokes) == (3 if mode == "silent" else 1)
        assert len(set(invokes)) == len(invokes) == 1 + len(misses)
        assert check.KEY not in session


@pytest.mark.parametrize(
    "mode",
    ["once", "twice", "silent", "changed", "route", "cancel", "exhausted", "index", "other", "off"],
)
async def test_input_metadata(monkeypatch, mode):
    path = details.DeviceDetails(None, None, timeout=0.1, request_gap=0)
    monkeypatch.setattr(path, "_guard", lambda _: None)
    calls = []
    misses = [{}] * 4 if mode == "exhausted" else []
    session = {"app": object(), "target": object(), "last_request": 0}

    async def receive(app, target, obj, prop, index):
        calls.append((obj, prop, index))
        if mode == "route":
            session["ignored_router_packets"] = 1
        if mode == "changed":
            raise ValueError("Unexpected identity")
        if mode == "cancel":
            raise asyncio.CancelledError
        if mode == "silent" or len(calls) <= (2 if mode == "twice" else 1):
            raise TimeoutError
        return [None] * 16

    monkeypatch.setattr(details, "read_property", receive)
    with check.scope(session, "network inputs", misses, enabled=mode != "off"):
        read = path._read(
            session,
            "binary-value,21",
            "description" if mode == "other" else "priority-array",
            1 if mode == "index" else None,
        )
        if mode in ("once", "twice"):
            assert await read == [None] * 16
            assert len(misses) == (1 if mode == "once" else 2)
            assert all(
                m["phase"] == "network inputs" and m["property"] == "priority-array" for m in misses
            )
        else:
            error = (
                asyncio.CancelledError
                if mode == "cancel"
                else (TimeoutError if mode in ("index", "other", "off") else ValueError)
            )
            with pytest.raises(error):
                await read
            assert len(calls) == (3 if mode == "silent" else 1)
    assert len(set(calls)) == 1 and check.KEY not in session


async def test_grouped_priority_loss_does_not_repeat_allocations_or_transfers(
    native_link, monkeypatch
):
    peer, _, _, native, _ = native_link
    actual = native.path._read_once
    missed = {}

    async def interrupt(session, obj, prop, index):
        context = session.get(check.KEY)
        if (
            context
            and prop == "priority-array"
            and context[0] in ("network input review", "apply network inputs")
        ):
            if context[0] not in missed:
                missed[context[0]] = context[1]
                raise TimeoutError
        return await actual(session, obj, prop, index)

    monkeypatch.setattr(native.path, "_read_once", interrupt)
    receipt, _, _ = await installed(native_link, monkeypatch, sampling="alternating-pulses")
    assert set(missed) == {"network input review", "apply network inputs"}
    assert all(len(m) == 1 for m in missed.values())
    assert receipt["intent"]["missed_preflight_reads"] == missed["apply network inputs"]
    assert receipt["result"]["operational"] and not receipt["pending"]
    assert peer.events.count(("state", "start-restore")) == peer.events.count(
        ("state", "end-restore")
    )


async def test_application_version_loss_rechecks_only_that_identity_field(native_link, monkeypatch):
    peer, _, _, native, target = native_link
    options = details.DeviceDetailsRequest(**target)
    actual = native.path._read_once
    missed, calls = [], []
    version = "application-software-version"

    async def interrupt(session, obj, prop, index):
        calls.append((str(obj), prop))
        if prop == version and calls.count((str(obj), prop)) == 1:
            raise TimeoutError
        return await actual(session, obj, prop, index)

    monkeypatch.setattr(native.path, "_read_once", interrupt)
    async with native.path._path(options) as session:
        PropertyEvidence.pin(session, options.router)
        with check.scope(session, "apply network inputs", missed):
            identity = await native.instances._identity(session, options.device)
        assert check.KEY not in session
    assert identity[version] == "authored-application"
    assert [obj for obj, key in calls if key == version] == [options.device] * 2
    assert sum(key == "object-identifier" for _, key in calls) == 1
    assert [(r["object"], r["property"]) for r in missed] == [(options.device, version)]
    assert ("state", "start-restore") not in peer.events


@pytest.mark.parametrize("kind", [3, 4], ids=["contact", "relay"])
@pytest.mark.parametrize("mode", ["lost", "unhealthy", "silent", "outside"])
async def test_missing_fan_flags_recheck_the_actual_point(native_link, monkeypatch, kind, mode):
    from bacpypes3.basetypes import StatusFlags
    from bms_tool.native_parallel_observation import fan_at_rest

    from .test_native_parallel_observation import serve_fan

    peer, _, _, native, target = native_link
    serve_fan(peer)
    points = {"fan_status": "binary-input,812", "fan_command": "binary-output,813"}
    oid = points["fan_status" if kind == 3 else "fan_command"]
    calls = []
    lost = []
    original = native.path._read_once

    async def miss(session, obj, prop, index):
        if obj == oid and prop == "status-flags":
            calls.append((obj, prop, index))
            if len(calls) == 1 or mode == "silent":
                raise TimeoutError
            if mode == "unhealthy":
                peer.changes[kind, 111] = StatusFlags([0, 1, 0, 0])
        return await original(session, obj, prop, index)

    monkeypatch.setattr(native.path, "_read_once", miss)
    opts = details.DeviceDetailsRequest(**target)
    async with native.path._path(opts) as session:
        PropertyEvidence.pin(session, opts.router)
        with check.scope(session, check.FAN_TOTALS, lost, enabled=mode != "outside"):
            work = fan_at_rest(native, session, points)
            if mode == "lost":
                assert await work == dict(fan_command=0, fan_status=0)
            elif mode == "unhealthy":
                with pytest.raises(ValueError, match="Unhealthy parallel fan"):
                    await work
            elif mode == "silent":
                with pytest.raises(ValueError, match="preflight is incomplete"):
                    await work
            else:
                with pytest.raises(TimeoutError):
                    await work
        assert check.KEY not in session
    count = {"silent": 3, "outside": 1}.get(mode, 2)
    assert calls == [(oid, "status-flags", None)] * count
    assert [(m["object"], m["property"]) for m in lost] == [(oid, "status-flags")] * (count - 1)
    assert peer.seen.count((kind, 77)) == 1
    assert ("state", "start-restore") not in peer.events
