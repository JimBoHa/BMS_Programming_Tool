"""Read-only monitor identity checks should survive ordinary slow routed replies."""

import asyncio
from types import SimpleNamespace

import pytest
from bms_tool import device_details as details
from bms_tool import native_window_observation as observation


def receipt():
    return {
        "identity": {"device": "device,721"},
        "compilation": {
            "points": {
                "flow": "analog-value,4",
                "duct": "analog-input,9",
                "pressure": "analog-input,10",
                "valve": "analog-output,11",
                "damper": "analog-output,12",
                "unrelated": "analog-value,310",
            }
        },
    }


@pytest.mark.parametrize("method", ["direct", "aligned", "registers", "controller-time"])
async def test_monitor_read_is_single_attempt_and_scoped_to_the_selected_program(
    method, monkeypatch
):
    intent = receipt()
    device = intent["identity"]["device"]
    path = details.DeviceDetails(None, None, timeout=0.5, request_gap=0)
    monkeypatch.setattr(path, "_guard", lambda s: None)
    native = SimpleNamespace(path=path)
    session = {"app": object(), "target": object(), "last_request": 0}
    calls = []
    durations = []
    original = asyncio.wait_for

    async def capture(coro, timeout):
        durations.append(timeout)
        return await original(coro, timeout)

    async def received(app, target, obj, prop, index):
        assert app is session["app"] and target is session["target"]
        calls.append((obj, prop, index))
        return 1

    monkeypatch.setattr(details, "read_property", received)
    monkeypatch.setattr(asyncio, "wait_for", capture)
    requests = [
        (device, "object-identifier", None),
        (device, "firmware-revision", None),
        (device, "system-status", None),
        (device, "last-restore-time", None),
        ("analog-input,9", "object-name", None),
        ("analog-output,11", "priority-array", None),
        ("analog-output,12", "device-type", None),
        ("analog-output,11", "priority-array", 1),
        ("analog-input,9", "priority-array", None),
        ("analog-value,310", "object-name", None),
        ("device,722", "last-restore-time", None),
        (device, "location", None),
    ]
    with observation.identity_budget(session, intent, method):
        for args in requests:
            assert await native.path._read(session, *args) == 1
    assert "slow_identity_properties" not in session
    assert await native.path._read(session, *requests[0]) == 1
    assert calls == requests + requests[:1]
    assert durations == [4.0 if method == "controller-time" else 0.5] * 7 + [0.5] * 6


@pytest.mark.parametrize("exc", [TimeoutError, asyncio.CancelledError, ValueError])
async def test_cancel_or_rejection_restores_original_budget_and_is_not_retried(exc):
    previous = frozenset({("device,725", "model-name")})
    session = {"slow_identity_properties": previous}
    with pytest.raises(exc):
        with observation.identity_budget(session, receipt(), "controller-time"):
            assert ("device,721", "object-identifier") in session["slow_identity_properties"]
            assert not previous.intersection(session["slow_identity_properties"])
            raise exc()
    assert session["slow_identity_properties"] is previous
