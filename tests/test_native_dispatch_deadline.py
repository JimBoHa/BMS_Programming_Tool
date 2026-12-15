"""A slow local receipt must not consume the controller's response window."""

import time
from types import SimpleNamespace

import pytest
from bms_tool import application_files as files
from bms_tool import native_elapsed_checkpoint as checkpoint

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_elapsed_checkpoint import attach, confirm, pending_clock


async def test_elapsed_receipt_work_precedes_response_window(native_link, monkeypatch):
    peer, _, _, native, target = native_link
    options, _, _ = await pending_clock(native_link)
    attach(peer)
    query = checkpoint.InstalledReview(
        **target, receipt_id=options.receipt_id, operation_id="verify-dispatch-deadline"
    )
    plan = await checkpoint.review(native, query)
    event = native.storage.event
    seen = []

    def slow_record(rid, stage, detail):
        if stage == checkpoint.EVENT:
            seen.append(rid)
            # Reproduce synchronous verification exceeding the file exchange watchdog.
            time.sleep(native.files.timeout + 2.1)
        return event(rid, stage, detail)

    monkeypatch.setattr(native.storage, "event", slow_record)
    result = await checkpoint.apply(native, confirm(plan), installed=True)
    assert seen == [options.receipt_id]
    assert peer.counters == [("binary-value,77", 33, None, None, 7)]
    steps = [item["stage"] for item in result["events"]]
    assert steps.count("elapsed-checkpoint-ack") == 1
    assert "elapsed-checkpoint-unconfirmed" not in steps
    assert result["latest_readback"]["status"] == "verified" and not result["pending"]


def test_only_local_work_is_excluded(monkeypatch):
    times = iter([12.0, 16.0])
    fake_loop = SimpleNamespace(time=lambda: next(times))
    monkeypatch.setattr(files, "asyncio", SimpleNamespace(get_running_loop=lambda: fake_loop))
    changed = []
    deadline = SimpleNamespace(when=lambda: 14.0, expired=lambda: False, reschedule=changed.append)
    seen = []
    assert files._guard_dispatch(deadline, None) is None
    files._guard_dispatch(deadline, seen.append)("packet")
    assert seen == ["packet"]
    assert changed == [18.0]  # two seconds remained before the local work


@pytest.mark.parametrize("limit,expired", [(9, False), (10, False), (12, True), (None, False)])
def test_expiry_before_local_work_stops_dispatch(monkeypatch, limit, expired):
    fake_loop = SimpleNamespace(time=lambda: 10.0)
    monkeypatch.setattr(files, "asyncio", SimpleNamespace(get_running_loop=lambda: fake_loop))
    deadline = SimpleNamespace(when=lambda: limit, expired=lambda: expired)
    seen = []
    with pytest.raises(TimeoutError, match="before dispatch"):
        files._guard_dispatch(deadline, seen.append)("packet")
    assert not seen


@pytest.mark.parametrize("error", [OSError, ValueError])
async def test_failed_local_guard_does_not_send(native_link, error):
    from bms_tool.device_details import DeviceDetailsRequest
    from bms_tool.property_evidence import PropertyEvidence

    peer, _, _, native, target = native_link
    attempts = []

    def veto(packet):
        attempts.append(packet.apduInvokeID)
        raise error("receipt refused")

    async with native.path._path(DeviceDetailsRequest(**target)) as session:
        PropertyEvidence.pin(session, target.get("router"))
        with pytest.raises(error, match="receipt refused"):
            await native.files.state(session, "start-backup", before_send=veto)
    assert len(attempts) == 1
    assert not any(event[0] == "state" for event in peer.events)
