"""A short interruption during the closing identity must not repeat backup mode."""

import asyncio

import pytest
from bms_tool import device_details as details
from bms_tool.native_window_observation import closing_identity

from .test_native_applications import native_link as native_link  # noqa: F401


@pytest.mark.parametrize("case", ["once", "twice", "lost", "changed", "route", "rejected"])
async def test_only_the_closing_read_can_repeat(native_link, monkeypatch, case):
    peer, _, _, native, target = native_link
    original = native.path._read_once
    calls = []
    sessions = []

    async def exercise(session, obj, prop, index):
        if ("state", "end-backup") in peer.events and prop == "object-name":
            calls.append((obj, prop, index))
            sessions.append(session)
            if case == "route":
                session["ignored_router_packets"] = 1
            if case == "rejected":
                raise ValueError("Explicit failure")
            if len(calls) <= {"twice": 2, "lost": 3}.get(case, 1):
                raise TimeoutError
            if case == "changed":
                return "Different station"
        return await original(session, obj, prop, index)

    monkeypatch.setattr(native.path, "_read_once", exercise)
    op = native.capture(**target, operation_id="closing-identity-check")
    if case in ("once", "twice"):
        response = await op
        record, files = native.storage.load(response["id"])
        assert files == peer.files
        assert response["closing_identity_misses"] == record["closing_identity_misses"]
        misses = record["closing_identity_misses"]
        assert len(misses) == len(calls) - 1
        assert all(
            x["property"] == "object-name" and x["object"] == target["device"] for x in misses
        )
    else:
        with pytest.raises((TimeoutError, ValueError)):
            await op
    assert len(set(calls)) == 1
    assert len(calls) == {"once": 2, "twice": 3, "lost": 3, "changed": 2}.get(case, 1)
    assert all("observation_identity_misses" not in session for session in sessions)
    assert [event for event in peer.events if event[0] == "state"] == [
        ("state", "start-backup"),
        ("state", "end-backup"),
    ]
    assert not any(e[0] == "write" for e in peer.events)


@pytest.mark.parametrize("case", ["outside", "cancel", "other", "indexed", "wrong-device", "full"])
async def test_identity_recovery_boundaries(monkeypatch, case):
    path = details.DeviceDetails(None, None, timeout=0.1, request_gap=0)
    monkeypatch.setattr(path, "_guard", lambda s: None)
    calls = []

    async def fail(*args):
        calls.append(args[2:])
        if case == "cancel":
            raise asyncio.CancelledError
        raise TimeoutError

    monkeypatch.setattr(details, "read_property", fail)
    old = set()
    session = dict(app=object(), target=object(), last_request=0, slow_identity_properties=old)
    audit = [{}] * 4 if case == "full" else []
    with closing_identity(session, "device,1", audit):
        if case != "outside":
            with pytest.raises(asyncio.CancelledError if case == "cancel" else TimeoutError):
                await path._read(
                    session,
                    "device,3" if case == "wrong-device" else "device,1",
                    "present-value" if case == "other" else "object-name",
                    1 if case == "indexed" else None,
                )
    if case == "outside":
        with pytest.raises(TimeoutError):
            await path._read(session, "device,1", "object-name")
    assert len(calls) == 1 and len(audit) == (4 if case == "full" else 0)
    assert (
        "observation_identity_misses" not in session and session["slow_identity_properties"] is old
    )
