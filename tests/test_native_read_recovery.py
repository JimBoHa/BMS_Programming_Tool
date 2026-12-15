"""Bounded file verification on an authored, isolated UDP application peer."""

import asyncio
import hashlib

import pytest
from bacpypes3.apdu import AbortPDU, AbortReason, AtomicWriteFileRequest
from bms_tool.app import create_app
from bms_tool.application_files import ReadDispatch, local_read_silence, stream_request
from bms_tool.native_applications import NativeReadback
from fastapi.testclient import TestClient
from pydantic import ValidationError

from .test_native_applications import apply_request, review
from .test_native_applications import native_link as native_link  # noqa: F401


def test_initial_verification_is_explicit_and_limited_to_supported_transfers():
    from bms_tool.native_applications import NativeApply, NativeCapture
    from bms_tool.native_inline_monitor_transfer import MonitorApply
    from bms_tool.native_snapshot_restore_transfer import RestoreApply

    for model in (MonitorApply, RestoreApply):
        assert model.model_fields["recover_missing_file_reply"].default is False
        with pytest.raises(ValidationError) as error:
            model.model_validate({"recover_missing_file_reply": 1})
        assert any(
            e["loc"] == ("recover_missing_file_reply",) and e["type"] == "bool_type"
            for e in error.value.errors()
        )
    for model in (NativeApply, NativeCapture):
        assert "recover_missing_file_reply" not in model.model_fields


@pytest.mark.parametrize(
    "case", ["once", "original", "default", "second", "abort", "before", "end"]
)
async def test_initial_verification_recovers_only_a_confirmed_file_read(
    native_link, monkeypatch, case
):
    from bms_tool.native_inline_monitor_transfer import MonitorApply, review

    from .test_native_inline_monitor import MonitorReview, observation_peer

    peer, bacnet, _, service, target = native_link
    observation_peer(peer, "")
    backup = await service.capture(**target, operation_id="initial-test-copy")
    monitor = await review(
        service,
        MonitorReview(
            **target,
            operation_id="initial-test-review",
            capture_id=backup["id"],
            snapshot_sha256=backup["snapshot_evidence_sha256"],
            first_instance=100,
        ),
    )

    async def transfer(monitor, **extra):
        req = MonitorApply(
            operation_id="initial-test-monitor",
            token=monitor["token"],
            review_sha256=monitor["review_sha256"],
            monitor_confirmed=True,
            application_transfer_confirmed=True,
            **extra,
        )
        return await service.apply_reviewed(req, default_edit=False, inline_kind="inline-monitor")

    if case == "original":
        applied = await transfer(monitor)
        assert applied["result"]["status"] == "verified"
        restore = await service.preview_snapshot_restore(
            **target,
            operation_id="initial-test-return",
            restore_capture_id=backup["id"],
            restore_snapshot_sha256=backup["snapshot_evidence_sha256"],
        )
    start = len(peer.events)
    ids = []
    original = peer.do_AtomicReadFileRequest

    async def interrupt(packet):
        after = ("state", "end-restore") in peer.events[start:]
        file_id = int(packet.fileIdentifier[1])
        offset = int(packet.accessMethod.streamAccess.fileStartPosition)
        if after == (case != "before") and (file_id, offset) == (3, 0):
            ids.append(packet.apduInvokeID)
            if len(ids) == 1 or case == "second":
                peer.events.append(("read", file_id, offset))
                if case == "abort":
                    await peer.response(
                        AbortPDU(True, packet.apduInvokeID, AbortReason.noResponse, context=packet)
                    )
                return
        await original(packet)

    monkeypatch.setattr(peer, "do_AtomicReadFileRequest", interrupt)
    if case == "end":
        peer.mode = "drop-end"
    if case == "original":
        receipt = await service.apply_snapshot_restore(
            operation_id="initial-test-restore",
            token=restore["token"],
            review_sha256=restore["review_sha256"],
            historical_application_confirmed=True,
            application_transfer_confirmed=True,
            recover_missing_file_reply=True,
        )
    else:
        extra = {} if case == "default" else {"recover_missing_file_reply": True}
        receipt = await transfer(monitor, **extra)

    events = peer.events[start:]
    result = receipt["result"]
    assert not bacnet.app.asap.clientTransactions and not bacnet.lock.locked()
    if case == "before":
        assert len(ids) == 1 and result["status"] == "not_sent"
        assert ("state", "start-restore") not in events
        assert not receipt["pending"] and "file_read_recovery" not in result
        return
    assert events.count(("state", "start-restore")) == 1
    assert events.count(("state", "end-restore")) == 1
    assert receipt == service.storage.receipt(receipt["intent"]["id"])
    assert receipt["intent"].get("recover_missing_file_reply", False) is (case != "default")
    tail = events[events.index(("state", "end-restore")) + 1 :]
    if case == "end":
        assert not ids and "file_read_recovery" not in result
        assert result["status"] == "unknown" and receipt["pending"]
        return
    assert tail[0] == ("state", "start-backup") and tail[-1] == ("state", "end-backup")
    assert all(x[0] == "read" for x in tail[1:-1])
    assert result["protocol_accepted"]
    if case in ("default", "abort"):
        assert len(ids) == 1
        assert not result.get("file_read_recovery", {}).get("attempts")
    else:
        assert len(ids) == len(set(ids)) == 2
        (attempt,) = result["file_read_recovery"]["attempts"]
        assert [attempt["original_invoke_id"], attempt["additional_invoke_id"]] == ids
        assert attempt["verified"] is (case != "second")
    if case in ("once", "original"):
        assert not receipt["pending"] and result["status"] == "verified"
        assert (
            result["operational"]
            and result["native_sha256"] == receipt["intent"]["native_payload_sha256"]
        )
        assert result["preservation"][
            "effective_saved_application_values_verified"
            if case == "original"
            else "native_graph_verified"
        ]
    else:
        assert receipt["pending"] and result["status"] == "unknown"


def test_extra_file_read_limit_requires_an_explicit_recovery_request():
    base = dict(operation_id="check-file-limit", receipt_id="a" * 32)
    assert NativeReadback(**base).max_extra_file_reads == 1
    for limit in (2, 3):
        with pytest.raises(ValidationError):
            NativeReadback(**base, max_extra_file_reads=limit)
        parsed = NativeReadback(**base, recover_missing_file_reply=True, max_extra_file_reads=limit)
        assert parsed.max_extra_file_reads == limit
    for invalid in (False, True, "2", 2.0, None, -1, 0, 4):
        with pytest.raises(ValidationError):
            NativeReadback(**base, recover_missing_file_reply=True, max_extra_file_reads=invalid)


@pytest.mark.parametrize(
    "limit,losses,fault,verified",
    [
        (2, 2, "", True),
        (3, 3, "", True),
        (2, 3, "", False),
        (3, 4, "", False),
        (3, 2, "same", False),
        (3, 2, "position", False),
        (3, 2, "server", False),
    ],
)
async def test_extra_file_reads_share_one_budget_and_never_retry_a_retry(
    native_link, monkeypatch, limit, losses, fault, verified
):
    peer, bacnet, _, service, _ = native_link
    first = await awaiting_read(native_link, monkeypatch)
    original = peer.do_AtomicReadFileRequest
    starts = len(peer.events)
    captures = service.storage.captures()
    reader = service.files.read
    blocks = [(11, 0), (12, 0), (3, 0), (3, 64)][:losses]
    if losses == 2 and not fault:
        blocks = [(3, 0), (3, 64)]
    seen = {key: [] for key in blocks}

    async def small(session, file_id, *, chunk, **kwargs):
        return await reader(session, file_id, chunk=64, **kwargs)

    async def miss(packet):
        access = packet.accessMethod.streamAccess
        block = (int(packet.fileIdentifier[1]), int(access.fileStartPosition))
        if block in seen:
            assert int(access.requestedOctetCount) == 64
            seen[block].append(packet.apduInvokeID)
            if len(seen[block]) == 1:
                if fault == "server" and block == blocks[1]:
                    await peer.response(
                        AbortPDU(True, packet.apduInvokeID, AbortReason.noResponse, context=packet)
                    )
                return
            if block == blocks[1]:
                if fault == "same":
                    return
                if fault == "position":
                    access.fileStartPosition = 1
        await original(packet)

    monkeypatch.setattr(service.files, "read", small)
    monkeypatch.setattr(peer, "do_AtomicReadFileRequest", miss)
    record = await service.reconcile(
        operation_id="verify-distinct-blocks",
        receipt_id=first["intent"]["id"],
        recover_missing_file_reply=True,
        max_extra_file_reads=limit,
    )
    outcome = record["latest_readback"]
    recovery = outcome["file_read_recovery"]
    assert recovery["maximum_extra_reads"] == limit
    attempts = recovery["attempts"]
    expected = blocks[:1] if fault == "server" else blocks[:limit]
    assert [(e["file"], e["offset"]) for e in attempts] == expected
    for key, ids in seen.items():
        assert len(ids) == len(set(ids)) == (2 if key in expected else 1)
    for event in attempts:
        key = (event["file"], event["offset"])
        assert seen[key] == [event["original_invoke_id"], event["additional_invoke_id"]]
        assert event["verified"] is (not (key == blocks[1] and fault in ("same", "position")))
    events = peer.events[starts:]
    assert events[0] == ("state", "start-backup") and events[-1] == ("state", "end-backup")
    assert all(e[0] == "read" for e in events[1:-1])
    assert record["intent"] == first["intent"] and record["result"] == first["result"]
    assert not bacnet.app.asap.clientTransactions and not bacnet.lock.locked()
    if verified:
        assert not record["pending"] and outcome["status"] == "verified"
        assert service.storage.load(outcome["verification_capture_id"])[1] == peer.files
    else:
        assert record["pending"] and outcome["status"] == "unknown"
        assert service.storage.captures() == captures and "verification_capture_id" not in outcome


async def awaiting_read(link, monkeypatch):
    peer, _, _, service, _ = link
    _, plan = await review(link)
    original = peer.do_AtomicReadFileRequest

    async def miss_at_verification(packet):
        if ("state", "end-restore") in peer.events:
            peer.mode = "drop-file-read"
        await original(packet)

    with monkeypatch.context() as scope:
        scope.setattr(peer, "do_AtomicReadFileRequest", miss_at_verification)
        first = await service.apply(**apply_request(plan))
    peer.mode = "normal"
    assert first["pending"] and first["result"]["protocol_accepted"]
    assert peer.events[-3:] == [("state", "start-backup"), ("read", 11, 0), ("state", "end-backup")]
    return first


async def test_readback_option_is_strict_session_scoped_and_never_a_capture_option(
    tmp_path, native_link
):
    peer, _, _, _, target = native_link
    app = create_app(tmp_path / "disconnected")
    api = "/api/bacnet/controller/native-application"
    body = dict(operation_id="check-backup", receipt_id="b" * 32, recover_missing_file_reply=True)
    with TestClient(app) as client:
        headers = {"X-Studio-Token": client.get("/api/session").json()["token"]}
        assert client.post(api + "/readback", json=body).status_code == 403
        reply = client.post(api + "/readback", json=body, headers=headers)
        assert reply.status_code == 422
        assert reply.json() == {"detail": "Native transfer receipt is unavailable."}
        extended = dict(body, max_extra_file_reads=3)
        assert client.post(api + "/readback", json=extended).status_code == 403
        reply = client.post(api + "/readback", json=extended, headers=headers)
        assert reply.status_code == 422 and reply.json() == {
            "detail": "Native transfer receipt is unavailable."
        }
        invalid = client.post(
            api + "/readback", json=dict(body, max_extra_file_reads=4), headers=headers
        )
        assert invalid.status_code == 422
        assert invalid.json()["detail"][0]["loc"][-1] == "max_extra_file_reads"
        wrong = dict(body, recover_missing_file_reply="yes")
        assert client.post(api + "/readback", json=wrong, headers=headers).status_code == 422
        capture = dict(**target, operation_id="check-capture", recover_missing_file_reply=True)
        invalid = client.post(api + "/capture", json=capture, headers=headers)
        assert invalid.status_code == 422
        assert invalid.json()["detail"][0]["loc"][-1] == "recover_missing_file_reply"
        capture = dict(**target, operation_id="capture-limit", max_extra_file_reads=2)
        invalid = client.post(api + "/capture", json=capture, headers=headers)
        assert invalid.status_code == 422
        assert invalid.json()["detail"][0]["loc"][-1] == "max_extra_file_reads"
        assert not peer.events
        assert client.get("/api/session").json()["field_network_open"] is False


async def test_cancellation_during_extra_read_does_not_repeat_or_retain_capture(
    native_link, monkeypatch
):
    peer, bacnet, _, service, _ = native_link
    first = await awaiting_read(native_link, monkeypatch)
    peer.mode = "drop-file-read"
    existing = service.storage.captures()
    start = len(peer.events)
    exchange = service.files.exchange

    async def cancel_extra(session, req, expected, **kwargs):
        if kwargs.get("before_send") and len(peer.events) > start:
            raise asyncio.CancelledError("Cancelled during additional read")
        return await exchange(session, req, expected, **kwargs)

    monkeypatch.setattr(service.files, "exchange", cancel_extra)
    with pytest.raises(ValueError, match="cancelled"):
        await service.reconcile(
            operation_id="cancel-verification",
            receipt_id=first["intent"]["id"],
            recover_missing_file_reply=True,
        )
    assert peer.events[start:] == [
        ("state", "start-backup"),
        ("read", 11, 0),
        ("state", "end-backup"),
    ]
    assert service.storage.captures() == existing
    assert service.storage.receipt(first["intent"]["id"]) == first
    assert not bacnet.app.asap.clientTransactions and not bacnet.lock.locked()


@pytest.mark.parametrize("opt_in", [True, False])
async def test_dropped_read_after_acknowledged_transfer(native_link, monkeypatch, opt_in):
    peer, bacnet, _, service, _ = native_link
    first = await awaiting_read(native_link, monkeypatch)
    original = peer.do_AtomicReadFileRequest
    start = len(peer.events)
    ids = []

    async def drop_one(packet):
        if (
            int(packet.fileIdentifier[1]) == 3
            and not packet.accessMethod.streamAccess.fileStartPosition
        ):
            ids.append(packet.apduInvokeID)
            if len(ids) == 1:
                peer.events.append(("read", 3, 0))
                return
        await original(packet)

    monkeypatch.setattr(peer, "do_AtomicReadFileRequest", drop_one)
    kwargs = {"recover_missing_file_reply": True} if opt_in else {}
    record = await service.reconcile(
        operation_id="observe-one-transfer", receipt_id=first["intent"]["id"], **kwargs
    )
    result = record["latest_readback"]
    assert record["result"] == first["result"] and record["intent"] == first["intent"]
    after = peer.events[start:]
    assert after[0] == ("state", "start-backup") and after[-1] == ("state", "end-backup")
    assert all(x[0] == "read" for x in after[1:-1])
    assert not bacnet.app.asap.clientTransactions and not bacnet.lock.locked()
    if opt_in:
        assert not record["pending"], result
        assert len(ids) == len(set(ids)) == 2
        assert result["status"] == "verified" and result["operational"]
        (event,) = result["file_read_recovery"]["attempts"]
        assert event["file"] == 3 and event["offset"] == 0 and event["verified"]
        assert [event["original_invoke_id"], event["additional_invoke_id"]] == ids
        assert (
            event["payload_sha256"] == hashlib.sha256(peer.files[3][: event["bytes"]]).hexdigest()
        )
        assert result["native_sha256"] == first["intent"]["native_payload_sha256"]
    else:
        assert record["pending"] and result["status"] == "unknown" and len(ids) == 1
        assert "file_read_recovery" not in result


@pytest.mark.parametrize("failure", ["same", "next", "cleanup", "wrong_offset", "server_abort"])
async def test_limited_read_ends_backup_once_even_on_another_failure(
    native_link, monkeypatch, failure
):
    peer, bacnet, _, service, _ = native_link
    first = await awaiting_read(native_link, monkeypatch)
    started = len(peer.events)
    snapshots = service.storage.captures()
    original = peer.do_AtomicReadFileRequest
    reads = []

    async def disrupt(packet):
        file_id = int(packet.fileIdentifier[1])
        reads.append(file_id)
        if (
            len(reads) == 1
            or (failure == "same" and len(reads) == 2)
            or (failure == "next" and file_id == 12)
        ):
            peer.events.append(("read", file_id, 0))
            return
        if failure == "server_abort":
            await peer.response(
                AbortPDU(True, packet.apduInvokeID, AbortReason.noResponse, context=packet)
            )
            return
        if failure == "wrong_offset":
            packet.accessMethod.streamAccess.fileStartPosition = 1
        if failure == "cleanup":
            peer.mode = "drop-end-backup"
        await original(packet)

    monkeypatch.setattr(peer, "do_AtomicReadFileRequest", disrupt)
    record = await service.reconcile(
        operation_id="recover-two-losses",
        receipt_id=first["intent"]["id"],
        recover_missing_file_reply=True,
    )
    result = record["latest_readback"]
    assert record["pending"] and result["status"] == "unknown"
    assert result["error"]
    assert peer.events[started] == ("state", "start-backup")
    assert peer.events[-1] == ("state", "end-backup")
    assert all(e[0] == "read" for e in peer.events[started + 1 : -1])
    assert not bacnet.app.asap.clientTransactions and not bacnet.lock.locked()
    assert service.storage.captures() == snapshots
    assert reads.count(11) == 2 and reads.count(12) <= 1
    (event,) = result["file_read_recovery"]["attempts"]
    assert event["verified"] is (failure in ("next", "cleanup"))
    assert event["original_invoke_id"] != event["additional_invoke_id"]
    if failure == "cleanup":
        assert "ending the backup session" in result["error"]
    if failure == "wrong_offset":
        assert "unexpected stream position" in result["error"]


@pytest.mark.parametrize("unacknowledged", [False, True])
async def test_closed_or_unacknowledged_transfer_ineligible(native_link, unacknowledged):
    peer, _, _, service, _ = native_link
    _, plan = await review(native_link)
    if unacknowledged:
        peer.mode = "drop-end"
    record = await service.apply(**apply_request(plan))
    assert record["pending"] is unacknowledged
    events = list(peer.events)
    with pytest.raises(ValueError, match="pending application with a confirmed transfer"):
        await service.reconcile(
            operation_id="ineligible-readback",
            receipt_id=record["intent"]["id"],
            recover_missing_file_reply=True,
        )
    assert peer.events == events and service.storage.receipt(record["intent"]["id"]) == record


def test_recovery_requires_operator_opt_in_and_exact_local_read_silence():
    values = dict(operation_id="verify-native", receipt_id="a" * 32)
    assert NativeReadback(**values).recover_missing_file_reply is False
    for value in ("true", 1, None):
        with pytest.raises(ValidationError):
            NativeReadback(**values, recover_missing_file_reply=value)
    request = stream_request(3, 64, 64)
    request.apduInvokeID = 7
    proof = {"response": None, "ignored_candidates": 0}
    dispatch = ReadDispatch()
    dispatch.packet("native_apdu_handoff", None, invoke_id=7)
    fault = AbortPDU(False, 7, AbortReason.noResponse)
    assert not local_read_silence(request, proof, fault, dispatch)
    dispatch.note("downstream_call_return")
    dispatch.note("awaiting_owned_future")
    assert local_read_silence(request, proof, fault, dispatch)
    assert local_read_silence(request, proof, TimeoutError(), dispatch)
    assert not local_read_silence(AtomicWriteFileRequest(), proof, fault, dispatch)
    for exc in (
        AbortPDU(True, 7, AbortReason.noResponse),
        AbortPDU(False, 8, AbortReason.noResponse),
        ValueError("no-response"),
        OSError("timeout"),
    ):
        assert not local_read_silence(request, proof, exc, dispatch)
    assert not local_read_silence(request, dict(proof, ignored_candidates=1), fault, dispatch)
    assert not local_read_silence(
        request, dict(proof, response={"reply": "rejected"}), fault, dispatch
    )
    assert not local_read_silence(request, None, fault, dispatch)


@pytest.mark.parametrize("fault", ["none", "missing", "late", "server", "wrong", "ignored"])
async def test_nonzero_offset_bound_to_original_read_and_fresh_invoke(
    native_link, monkeypatch, fault
):
    peer, _, _, service, _ = native_link
    first = await awaiting_read(native_link, monkeypatch)
    original = peer.do_AtomicReadFileRequest
    requests = []
    dropped = []
    # Ask for small blocks so an interior File 3 read is necessary.
    reader = service.files.read

    async def small(session, file_id, *, chunk, **kwargs):
        return await reader(session, file_id, chunk=64, **kwargs)

    async def miss(packet):
        fi = int(packet.fileIdentifier[1])
        offset = int(packet.accessMethod.streamAccess.fileStartPosition)
        count = int(packet.accessMethod.streamAccess.requestedOctetCount)
        requests.append((fi, offset, count, packet.apduInvokeID))
        if (fi, offset) == (3, 64) and fault != "none":
            if not dropped:
                dropped.append(packet)
                if fault == "server":
                    await peer.response(
                        AbortPDU(True, packet.apduInvokeID, AbortReason.noResponse, context=packet)
                    )
                if fault == "wrong":
                    packet.accessMethod.streamAccess.fileStartPosition = offset + 1
                    await original(packet)
                if fault == "ignored":
                    from bacpypes3.apdu import SimpleAckPDU

                    bad = SimpleAckPDU(context=packet)
                    bad.apduService = 7
                    await peer.response(bad)
                return
            if fault == "late":
                await original(dropped[0])
        await original(packet)

    monkeypatch.setattr(service.files, "read", small)
    monkeypatch.setattr(peer, "do_AtomicReadFileRequest", miss)
    events_before = len(peer.events)
    record = await service.reconcile(
        operation_id="recover-interior",
        receipt_id=first["intent"]["id"],
        recover_missing_file_reply=True,
    )
    result = record["latest_readback"]
    attempts = result["file_read_recovery"]["attempts"]
    interior = [row for row in requests if row[:2] == (3, 64)]
    additional = fault in ("missing", "late")
    assert len(interior) == 1 + int(additional)
    assert len(attempts) == int(additional)
    assert sum(row[:2] == (3, 0) for row in requests) == 1
    if additional:
        a, b = interior
        assert a[:3] == b[:3] == (3, 64, 64) and a[3] != b[3]
        (event,) = attempts
        assert event["verified"] and event["offset"] == 64 and event["requested"] == 64
        assert event["payload_sha256"] == hashlib.sha256(peer.files[3][64:128]).hexdigest()
    if additional or fault == "none":
        assert not record["pending"] and result["status"] == "verified"
        assert service.storage.load(result["verification_capture_id"])[1] == peer.files
    else:
        assert record["pending"] and result["status"] == "unknown"
        assert "verification_capture_id" not in result
    new_events = peer.events[events_before:]
    assert new_events[0] == ("state", "start-backup")
    assert new_events[-1] == ("state", "end-backup")
    assert all(e[0] == "read" for e in new_events[1:-1])
