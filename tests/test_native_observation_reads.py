"""Real, isolated BACnet exchanges with delayed or lost replies and strict replay."""

import asyncio
import time

import pytest
from bacpypes3.apdu import AbortPDU, AbortReason
from bms_tool import device_details as details
from bms_tool import native_inline_grouped_readback as grouped
from bms_tool import native_observation_reads as reads
from bms_tool import native_window_observation as window
from bms_tool import native_window_stamps as stamps
from bms_tool.property_evidence import PropertyEvidence

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_grouped_readback import control
from .test_native_observation_file import lose_file_reply
from .test_native_observation_identity import receipt
from .test_native_window_evidence import timed_peer


@pytest.mark.parametrize("mode", ["ok", "lost", "twice", "silent", "abort", "ordinary", "route"])
async def test_only_an_unanswered_poll_may_be_requested_again(native_link, monkeypatch, mode):
    peer, _, _, native, target = native_link
    selectors = {k: ["analog-value,7", 85] for k in ("clock", "closing_clock")}
    tick = timed_peer(peer, selectors, monkeypatch)
    ordinary = peer.do_ReadPropertyMultipleRequest
    invokes = []
    opts = details.DeviceDetailsRequest(**target)
    losses = {"ok": 0, "twice": 2, "silent": 3}.get(mode, 1)
    missed = None if mode == "ordinary" else []
    async with native.path._path(opts) as session:
        PropertyEvidence.pin(session, opts.router)

        async def callback(packet):
            invokes.append(packet.apduInvokeID)
            if mode == "abort":
                return await peer.response(
                    AbortPDU(True, packet.apduInvokeID, AbortReason.noResponse, context=packet)
                )
            if mode == "route":
                session["ignored_router_packets"] = 1
            if len(invokes) <= losses:
                return await lose_file_reply(peer, monkeypatch, ordinary, packet)
            return await ordinary(packet)

        monkeypatch.setattr(peer, "do_ReadPropertyMultipleRequest", callback)
        start = time.monotonic()

        async def call():
            return await reads.poll(
                native,
                session,
                missed,
                0,
                lambda: stamps.sample(native, session, opts.device, selectors),
                lambda: time.monotonic() - start,
                deadline=25,
                limit=8,
            )

        if mode in ("ok", "lost", "twice"):
            requested, (row, bounds) = await call()
            assert set(row) == set(selectors) and bounds[0] == bounds[1]
            assert len(missed) == losses and tick.polls == losses + 1
            assert all(first < last < requested for _, first, last in missed)
            assert len(invokes) == losses + 1
        else:
            with pytest.raises((TimeoutError, ValueError)):
                await call()
            assert len(invokes) == (3 if mode == "silent" else 1)
        assert len(set(invokes)) == len(invokes)
        assert "track_observation_poll" not in session


@pytest.mark.parametrize(
    "mode", ["once", "twice", "silent", "identity", "cancel", "route", "index", "unselected"]
)
async def test_scoped_station_identity_timeout(monkeypatch, mode):
    path = details.DeviceDetails(None, None, timeout=0.5, request_gap=0)
    monkeypatch.setattr(path, "_guard", lambda _: None)
    session = {"app": object(), "target": object(), "last_request": 0}
    args = (
        "device,721",
        "location" if mode == "unselected" else "object-identifier",
        1 if mode == "index" else None,
    )
    calls, missed = [], []

    async def reply(app, target, obj, prop, index):
        calls.append((obj, prop, index))
        if mode == "identity":
            raise ValueError("Mismatched response")
        if mode == "cancel":
            raise asyncio.CancelledError
        if mode == "route":
            session["ignored_router_packets"] = 1
        if mode == "silent" or len(calls) <= (2 if mode == "twice" else 1):
            raise TimeoutError
        return 27

    monkeypatch.setattr(details, "read_property", reply)
    with window.identity_budget(session, receipt(), "controller-time", missed=missed):
        if mode in ("once", "twice"):
            assert await path._read(session, *args) == 27
            assert len(missed) == (1 if mode == "once" else 2)
        else:
            cause = {"cancel": asyncio.CancelledError, "identity": ValueError}.get(
                mode, TimeoutError
            )
            with pytest.raises(cause):
                await path._read(session, *args)
            assert len(missed) == (2 if mode == "silent" else 0)
    assert calls == [args] * (len(missed) + 1)
    assert "observation_identity_misses" not in session
    assert "slow_identity_properties" not in session


@pytest.mark.parametrize("fault", ["before", "after", "none"])
def test_valve_limits_still_apply_on_both_sides_of_a_missing_reply(fault):
    full = control()
    rows = full[:7] + full[17:]
    selectors = set(full[0]) - {"requested", "received"}
    missed = [[7, 3.6, 8.1]]
    assert grouped.compare_control(rows, selectors)["status"] == "mismatch"
    if fault != "none":
        rows[6 if fault == "before" else 7]["proposed_valve"] = 100.0
    result = grouped.compare_control(rows, selectors, missed=missed)
    assert result["missed_polls"] == 1
    if fault == "none":
        assert result["status"] == "matched"
    else:
        assert result["status"] == "mismatch" and result["errors"]["above_allowed"] == 1


@pytest.mark.parametrize(
    "bad",
    [
        None,
        -1,
        [[True, 0, 4]],
        [[2, 0, 4]],
        [[1, 1.5, 0]],
        [[1, 0, 4.9]],
        [[1, 0.0, 4]],
        [[1, 1, 1.2]],
        [[1, 1, 2], [1, 1.5, 4]],
        [[1, 1, 2], [1, 2.1, 4]],
        [[1, 1, 2], [1, 2.3, 3], [1, 3.5, 4]],
    ],
)
def test_replay_rejects_unexplained_and_overlapping_gaps(bad):
    rows = [{"requested": 0, "received": 0.5}, {"requested": 5, "received": 5.1}]
    if bad is None:
        assert reads.gaps(rows, bad, 10) == set()
    else:
        with pytest.raises(ValueError, match="poll|budget"):
            reads.gaps(rows, bad, 10)
