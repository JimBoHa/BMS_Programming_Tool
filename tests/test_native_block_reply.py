"""Exercise the File 3 reply window on the isolated application peer."""

import asyncio

import pytest
from bacpypes3.apdu import AtomicWriteFileACK
from bms_tool import bacnet_exchange

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_order_recovery_transfer import selected_target
from .test_native_snapshot_restore import apply_request, prepared


@pytest.mark.parametrize("routed", [False, True])
async def test_retained_write_accepts_one_late_matching_response(native_link, monkeypatch, routed):
    peer, client, _, native, _ = native_link
    async with selected_target(native_link, routed) as target:
        _, _, plan = await prepared(
            native_link, target, compressed=False, desired_modules=38, current_modules=41
        )
        transport = native.files
        prior_timeout = client.app.device_object.apduTimeout
        plain_timeout = transport.timeout
        transport.block_reply_timeout = 0.6
        timers = []
        send = peer.response
        seen = []
        original = bacnet_exchange.ClientSSM

        class TimedSSM(original):
            def start_timer(self, milliseconds):
                if getattr(self.segmentAPDU, "apduService", None) == 7:
                    timers.append((milliseconds, self.numberOfApduRetries))
                return super().start_timer(milliseconds)

        # A short device APDU timer must not silently cut short the approved
        # block window. Keep the different normal request budget in place.
        client.app.device_object.apduTimeout = 70
        monkeypatch.setattr(bacnet_exchange, "ClientSSM", TimedSSM)

        async def slow_second_block(response):
            if isinstance(response, AtomicWriteFileACK):
                seen.append(int(response.fileStartPosition))
                if len(seen) == 2:
                    await asyncio.sleep(0.20)
            return await send(response)

        monkeypatch.setattr(peer, "response", slow_second_block)
        try:
            result = await native.apply_snapshot_restore(**apply_request(plan))
            assert result["result"]["status"] == "verified", result["result"]["errors"]
            assert not result["pending"]
            assert timers and set(timers) == {(600, 0)}
            assert len(seen) > 2 and seen == sorted(set(seen))
            blocks = [event for event in peer.events if event[0] == "write"]
            assert seen == [event[2] for event in blocks]
            assert sum(event[3] for event in blocks) == len(peer.files[3])
            assert transport.timeout == plain_timeout
            assert client.app.device_object.apduTimeout == 70
        finally:
            client.app.device_object.apduTimeout = prior_timeout


@pytest.mark.parametrize("failure", ["lost", "wrong-offset"])
async def test_missing_or_invalid_block_stops_without_resend(native_link, monkeypatch, failure):
    peer, _, _, native, _ = native_link
    _, _, plan = await prepared(native_link, compressed=False, desired_modules=38)
    native.files.block_reply_timeout = 0.3
    send = peer.response
    seen = []

    async def bad_reply(response):
        if isinstance(response, AtomicWriteFileACK):
            seen.append(int(response.fileStartPosition))
            if len(seen) == 2:
                if failure == "lost":
                    return
                await asyncio.sleep(0.15)
                response.fileStartPosition = 0
        return await send(response)

    monkeypatch.setattr(peer, "response", bad_reply)
    result = await native.apply_snapshot_restore(**apply_request(plan))
    assert result["pending"] and result["result"]["status"] == "unknown"
    assert not result["result"]["protocol_accepted"] and result["result"]["may_have_applied"]
    assert result["events"][-1]["stage"] == "dispatch-application-block"
    assert seen == [0, 384]
    assert [event[2] for event in peer.events if event[0] == "write"] == seen
    assert native.storage.receipt(result["intent"]["id"]) == result


@pytest.mark.parametrize("seconds", [0, -1, True, "1", 15.01, float("nan"), float("inf")])
def test_invalid_window_cannot_be_selected(seconds):
    from bms_tool.application_files import ApplicationFiles

    with pytest.raises(ValueError, match="File 3 block reply window"):
        ApplicationFiles(None, writable_files={3}, block_reply_timeout=seconds)
    with pytest.raises(ValueError, match="restore reply window"):
        ApplicationFiles(None, writable_files={3}, restore_reply_timeout=seconds)


@pytest.mark.parametrize("error", ["file", "callback", "retry", "conflict", "not-write"])
async def test_cannot_extend_other_services_or_bypass_single_attempt(error):
    from bacpypes3.apdu import AtomicWriteFileRequest, ReadPropertyRequest
    from bacpypes3.basetypes import (
        AtomicWriteFileRequestAccessMethodChoice,
        AtomicWriteFileRequestAccessMethodChoiceStreamAccess,
    )

    request = AtomicWriteFileRequest(
        fileIdentifier=(10, 11 if error == "file" else 3),
        accessMethod=AtomicWriteFileRequestAccessMethodChoice(
            streamAccess=AtomicWriteFileRequestAccessMethodChoiceStreamAccess(
                fileStartPosition=0, fileData=b"block"
            )
        ),
    )
    if error == "not-write":
        request = ReadPropertyRequest(objectIdentifier=("file", 3), propertyIdentifier="file-size")
    with pytest.raises(ValueError, match="reviewed File 3 stream write"):
        await bacnet_exchange.confirmed_exchange(
            None,
            request,
            single_attempt=error != "retry",
            before_send=None if error == "callback" else pytest.fail,
            response_timeout=3 if error == "conflict" else None,
            block_reply_timeout=15,
        )


async def test_local_native_service_advertises_separate_deadlines(tmp_path):
    from bms_tool.app import create_app

    app = create_app(tmp_path)
    async with app.router.lifespan_context(app):
        native = app.state.native_applications
        limits = native.status()["limits"]
        assert limits["application_block_reply_seconds"] == 15
        assert limits["restore_reply_seconds"] == 15
        assert limits["request_seconds"] == native.files.timeout == 4
        assert limits["operation_seconds"] == 1800
        assert native.wire.transport.block_reply_timeout is None
        assert native.wire.transport.restore_reply_timeout is None


@pytest.mark.parametrize(
    "invalid", ["backup", "restart", "callback", "retry", "mixed", "clock", "other"]
)
async def test_restore_window_does_not_extend_other_operations(invalid):
    from bacpypes3.apdu import ReadPropertyRequest, ReinitializeDeviceRequest

    state = {"backup": "start-backup", "restart": "warmstart"}.get(invalid, "start-restore")
    request = ReinitializeDeviceRequest(reinitializedStateOfDevice=state)
    if invalid == "other":
        request = ReadPropertyRequest(objectIdentifier=("file", 3), propertyIdentifier="file-size")
    with pytest.raises(ValueError, match="single guarded restore"):
        await bacnet_exchange.confirmed_exchange(
            None,
            request,
            single_attempt=invalid != "retry",
            before_send=None if invalid == "callback" else pytest.fail,
            response_timeout=2 if invalid == "clock" else None,
            block_reply_timeout=3 if invalid == "mixed" else None,
            restore_reply_timeout=15,
        )


@pytest.mark.parametrize("case", ["both-delayed", "lost-start", "lost-end"])
async def test_routed_restore_boundaries_use_one_owned_reply_timer(native_link, monkeypatch, case):
    from bacpypes3.apdu import SimpleAckPDU

    peer, client, _, native, _ = native_link
    async with selected_target(native_link, True) as target:
        _, _, plan = await prepared(
            native_link, target, compressed=False, desired_modules=38, current_modules=41
        )
        timers = []
        sent = []
        original = bacnet_exchange.ClientSSM
        send = peer.response

        class TimedSSM(original):
            def start_timer(self, milliseconds):
                if getattr(self.segmentAPDU, "apduService", None) == 20:
                    timers.append((milliseconds, self.numberOfApduRetries))
                return super().start_timer(milliseconds)

        async def delay(reply):
            if (
                isinstance(reply, SimpleAckPDU)
                and reply.apduService == 20
                and peer.events[-1][1] in ("start-restore", "end-restore")
            ):
                state = peer.events[-1][1]
                sent.append(state)
                if case == "lost-" + state.split("-")[0]:
                    return
                await asyncio.sleep(0.2)
            return await send(reply)

        initial = client.app.device_object.apduTimeout
        standard = native.files.timeout
        client.app.device_object.apduTimeout = 70
        native.files.restore_reply_timeout = 0.6
        monkeypatch.setattr(bacnet_exchange, "ClientSSM", TimedSSM)
        monkeypatch.setattr(peer, "response", delay)
        try:
            record = await native.apply_snapshot_restore(**apply_request(plan))
            assert native.files.timeout == standard
            assert client.app.device_object.apduTimeout == 70
            assert (600, 0) in timers and all(retries == 0 for _, retries in timers)
            assert sent == (
                ["start-restore"] if case == "lost-start" else ["start-restore", "end-restore"]
            )
            if case == "both-delayed":
                assert not record["pending"] and record["result"]["status"] == "verified"
            else:
                assert record["pending"] and record["result"]["status"] == "unknown"
                assert record["events"][-1]["stage"] == "dispatch-" + sent[-1]
                if case == "lost-start":
                    assert not any(event[0] == "write" for event in peer.events)
        finally:
            client.app.device_object.apduTimeout = initial
