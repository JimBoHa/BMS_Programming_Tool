"""Only independent, attributed reads can clear a reviewed identifier."""

import asyncio
import gc
from types import MethodType, SimpleNamespace

import pytest
from bacpypes3.apdu import AbortPDU, AbortReason
from bms_tool import native_inline_monitor_transfer as monitor
from bms_tool.device_details import DeviceDetailsRequest
from bms_tool.property_evidence import PropertyEvidence, _ReadDispatch

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_monitor import observation_peer


@pytest.mark.parametrize(
    "fault",
    ["normal", "slower-first", "slower-last", "collision", "lost-first", "collision-after-loss"],
)
async def test_identified_udp_reads(native_link, fault):
    peer, _, _, service, target = native_link
    observation_peer(peer, fault)
    previous = peer.do_ReadPropertyRequest
    waits = []

    async def order(self, req):
        if fault.startswith("slower-") and int(req.objectIdentifier[1]) % 2 == int(
            fault == "slower-last"
        ):
            await asyncio.sleep(0.04)
        return await previous(req)

    async def stagger(delay):
        waits.append(delay)
        # Let the authored peer respond out of order inside its 100 ms deadline.
        await asyncio.sleep(0.021)

    peer.do_ReadPropertyRequest = MethodType(order, peer)
    points = [f"analog-value,{i}" for i in range(100, 107)]
    async with service.path._path(DeviceDetailsRequest(**target)) as session:
        PropertyEvidence.pin(session, None)
        mux = session["app"].nsap.local_adapter.clientPeer.multiplexer
        original = mux.confirmation
        if fault.startswith("slower-"):
            with pytest.MonkeyPatch.context() as local:
                local.setattr(
                    monitor, "asyncio", SimpleNamespace(TaskGroup=asyncio.TaskGroup, sleep=stagger)
                )
                await monitor.confirm_paired_absence(service, session, points)
            assert waits == [0.12] * 3
        elif fault.startswith("collision"):
            with pytest.raises(ValueError, match="did not confirm"):
                await monitor.confirm_paired_absence(service, session, points)
        else:
            await monitor.confirm_paired_absence(service, session, points)
        assert mux.confirmation == original
        assert not session["app"].asap.clientTransactions
        assert not session["app"]._requests.get(session["target"])
        if fault.startswith("collision"):
            assert len(peer.clearance_reads) <= 4
        else:
            assert len(set(peer.clearance_reads)) == 7
            assert len(peer.clearance_reads) == (8 if fault == "lost-first" else 7)
        assert ("state", "start-restore") not in peer.events


@pytest.mark.parametrize("fault", ["lost-first", "collision-after-loss", "silent", "collision"])
async def test_owned_client_timer_expires_first(native_link, fault):
    peer, _, _, service, target = native_link
    observation_peer(peer, fault)
    async with service.path._path(DeviceDetailsRequest(**target)) as session:
        PropertyEvidence.pin(session, None)
        session["app"].device_object.apduTimeout = 50
        service.files.timeout = 0.5
        points = ["analog-value,100", "analog-value,101"]
        if fault == "lost-first":
            await monitor.confirm_paired_absence(service, session, points)
            assert len(set(peer.clearance_reads)) == 2
        else:
            with pytest.raises(ValueError, match="did not confirm"):
                await monitor.confirm_paired_absence(service, session, points)
        assert sum(p[1] == 100 for p in peer.clearance_reads) == (1 if fault == "collision" else 2)
        assert sum(p[1] == 101 for p in peer.clearance_reads) <= 1
        assert ("state", "start-restore") not in peer.events
        assert not session["app"].asap.clientTransactions
        assert not session["app"]._requests.get(session["target"])


@pytest.mark.parametrize(
    "fault",
    ["server", "reason", "request", "abort", "unknown", "receive", "filter", "send", "wait"],
)
def test_nonlocal_or_unattributed_failure_cannot_trigger_allocation_retry(fault):
    observer = _ReadDispatch(None)
    observer.note("exchange_registered", invoke_id=None if fault == "unknown" else 44)
    if fault != "send":
        observer.note("downstream_call_return")
    if fault != "wait":
        observer.note("awaiting_owned_future")
    abort = AbortPDU(
        srv=fault == "server",
        reason=AbortReason.other if fault == "reason" else AbortReason.noResponse,
        invoke_id=11 if fault == "abort" else 44,
    )
    assert not observer.local_silence(
        SimpleNamespace(apduInvokeID=15 if fault == "request" else 44),
        abort,
        {"response": True} if fault == "receive" else {},
        int(fault == "filter"),
    )


async def test_combined_scope_does_not_leak_across_pairs(monkeypatch):
    events = []
    pending = set()

    async def one(native, session, group):
        (point,) = group
        pending.add(point)
        assert len(pending) <= 2
        events.append((point, set(pending)))
        try:
            if point == 0:
                await asyncio.sleep(0.2)
            elif point == 1:
                raise ValueError("busy")
        finally:
            pending.remove(point)

    monkeypatch.setattr(monitor, "confirm_individual_absence", one)
    with pytest.raises(ValueError, match="busy"):
        await monitor.confirm_paired_absence(None, {"app": object()}, list(range(8)))
    assert events == [(0, {0}), (1, {0, 1})]
    assert not pending


async def test_no_approval_for_cancelled_or_unchecked_identifier(monkeypatch):
    async def cancel(native, session, points):
        raise asyncio.CancelledError

    monkeypatch.setattr(monitor, "confirm_individual_absence", cancel)
    with pytest.raises(ValueError, match="cancelled"):
        await monitor.confirm_paired_absence(None, {"app": object()}, ["one"])
    with pytest.raises(ValueError, match="serial"):
        await monitor.confirm_paired_absence(
            None, {"app": SimpleNamespace(mstp_link=object())}, ["one"]
        )
    for points in ([], ["one", "one"]):
        with pytest.raises(ValueError, match="distinct"):
            await monitor.confirm_paired_absence(None, {}, points)


async def test_paired_monitor_undergoes_both_complete_identifier_surveys(native_link, monkeypatch):
    from bms_tool.native_inline_monitor import compile_monitor

    from .test_native_inline_grouped import FIRST, capture, joined, serve_inputs
    from .test_native_window_observation import collect_before_restore, install_budget_peer

    peer, _, _, service, target = native_link
    observation_peer(peer, "", first_instance=FIRST, allocated_count=1200)
    serve_inputs(peer)
    install_budget_peer(peer)
    peer.budget[863] = 210000
    peer.files = joined()
    collect_before_restore(service, monkeypatch)
    # Both peers share the test loop. Reclaim discarded drawings before
    # each full survey so a collection cannot consume both replies' deadlines.
    survey = monitor.confirm_paired_absence

    async def after_drawing(native, session, points):
        gc.collect()
        return await survey(native, session, points)

    monkeypatch.setattr(monitor, "confirm_paired_absence", after_drawing)
    source = await capture(service, target, "paired")
    result, graph = compile_monitor(peer.files, FIRST, window_probe="clock-30", compact_window=True)
    peer.decode_image(result)
    options = monitor.ClockMonitorReview(
        **target,
        **source,
        operation_id="paired-review",
        first_instance=FIRST,
        window_probe="clock-30",
        compact_window=True,
        paired_allocation_reads=True,
    )

    async def local_time(delay):
        await asyncio.sleep(0 if delay == 0.12 else delay)

    monkeypatch.setattr(
        monitor, "asyncio", SimpleNamespace(TaskGroup=asyncio.TaskGroup, sleep=local_time)
    )
    model = await monitor.review(service, options)
    assert model["paired_allocation_reads"] is True
    assert model["live_review"]["paired_allocation_reads"] is True
    assert (
        len(set(peer.clearance_reads)) == len(peer.clearance_reads) == len(graph["added_objects"])
    )
    first = set(peer.clearance_reads)
    reviewed = service.plans[model["token"]]
    replaced = {
        **reviewed,
        "options": options.model_copy(update={"paired_allocation_reads": False}),
    }
    with pytest.raises(ValueError, match="changed"):
        monitor.validate_review(replaced)
    peer.clearance_reads.clear()
    response = await service.apply_reviewed(
        monitor.MonitorApply(
            operation_id="paired-apply",
            token=model["token"],
            review_sha256=model["review_sha256"],
            application_transfer_confirmed=True,
            monitor_confirmed=True,
        ),
        default_edit=False,
        inline_kind=monitor.KIND,
    )
    assert response["result"]["status"] == "verified", response["result"]
    assert first == set(peer.clearance_reads) and len(first) == len(peer.clearance_reads)
    assert response["intent"]["paired_allocation_reads"] is True
    assert peer.files[3] == result


async def test_paired_grouped_guard_rechecks_identity_budget_and_signals(monkeypatch):
    from bms_tool import native_inline_grouped as grouped

    events = []

    async def identity(session, device):
        events.append(("identity", device))
        return {"device": device}, None

    async def budget(native, session, detail, compiled):
        events.append(("budget", detail["device"]))
        return {"maximum": 200, "allocated": 50, "allocator": 70}

    async def operating(native, session, detail, compiled, *, grouped_observation):
        assert grouped_observation
        events.append(("signals", detail["device"]))
        return {}

    async def pair(native, session, points):
        events.append(("paired", points))

    monkeypatch.setattr(grouped, "budget", budget)
    monkeypatch.setattr(monitor, "operating_state", operating)
    monkeypatch.setattr(monitor, "confirm_paired_absence", pair)
    added = ["analog-value,71", "analog-value,72"]
    actual = await grouped.guard(
        SimpleNamespace(identity=identity),
        None,
        {"device": "device,1"},
        {"added_objects": added},
        paired=True,
    )
    assert actual["confirmed_absent"] == 2 and actual["paired_allocation_reads"] is True
    assert [e[0] for e in events] == [
        "budget",
        "signals",
        "paired",
        "identity",
        "budget",
        "signals",
    ]
    assert events[2][1] == added
