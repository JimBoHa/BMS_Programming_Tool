"""Bounded metadata and block reads for a standalone backup on an isolated peer."""

import pytest
from bacpypes3.apdu import AbortPDU, AbortReason
from bms_tool.application_store import evidence
from bms_tool.native_applications import NativeBackupCapture
from bms_tool.native_runtime_io_transfer import IOReadback

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_observation_file import lose_file_reply


async def test_read_recovery_is_explicit_and_exclusive_to_backup(native_link):
    _, _, _, _, target = native_link
    request = dict(**target, operation_id="backup-options")
    assert NativeBackupCapture(**request).recover_missing_backup_reads is False
    for invalid in (1, 0, None, "true"):
        with pytest.raises(ValueError, match="recover_missing_backup_reads"):
            NativeBackupCapture(**request, recover_missing_backup_reads=invalid)
    with pytest.raises(ValueError, match="recover_missing_backup_reads"):
        IOReadback(**request, receipt_id="a" * 32, recover_missing_backup_reads=True)


@pytest.mark.parametrize("file", [11, 12, 3])
async def test_one_silent_block_can_be_recovered_without_repeating_state(
    native_link, monkeypatch, file
):
    peer, bacnet, _, service, target = native_link
    ordinary = peer.do_AtomicReadFileRequest
    selected = []

    async def read(packet):
        if (
            packet.fileIdentifier[1] == file
            and not packet.accessMethod.streamAccess.fileStartPosition
        ):
            selected.append(packet.apduInvokeID)
            if len(selected) == 1:
                return await lose_file_reply(peer, monkeypatch, ordinary, packet)
        return await ordinary(packet)

    monkeypatch.setattr(peer, "do_AtomicReadFileRequest", read)
    result = await service.capture(
        **target, operation_id="routed-backup", recover_missing_backup_reads=True
    )
    recovery = result["read_recovery"]
    assert recovery["properties"] == []
    (event,) = recovery["files"]
    assert event["file"] == file and event["offset"] == 0 and event["verified"] is True
    assert selected == [event["original_invoke_id"], event["additional_invoke_id"]]
    assert selected[0] != selected[1]
    assert evidence({k: v for k, v in result.items() if k != "evidence_sha256"}) == result
    stored, files = service.storage.load(result["id"])
    assert "read_recovery" not in stored
    assert set(files) == {3, 11, 12} and all(files.values())
    assert result["snapshot_evidence_sha256"] == stored["evidence_sha256"]
    assert not result["read_only"] and not result["backup_effects"]["writes_application"]
    assert [e for e in peer.events if e[0] != "read"] == [
        ("state", "start-backup"),
        ("state", "end-backup"),
    ]
    assert not bacnet.app.asap.clientTransactions and not bacnet.lock.locked()


@pytest.mark.parametrize("mode", ["second-file", "abort", "end"])
async def test_read_budget_is_shared_and_cannot_repeat_state_or_recover_abort(
    native_link, monkeypatch, mode
):
    peer, bacnet, _, service, target = native_link
    ordinary = peer.do_AtomicReadFileRequest
    calls = []
    if mode == "end":
        peer.mode = "drop-end-backup"

    async def read(packet):
        file = int(packet.fileIdentifier[1])
        calls.append(file)
        if mode == "abort":
            return await peer.response(
                AbortPDU(True, packet.apduInvokeID, AbortReason.noResponse, context=packet)
            )
        if file in (11, 12) and calls.count(file) == 1 and mode == "second-file":
            return await lose_file_reply(peer, monkeypatch, ordinary, packet)
        return await ordinary(packet)

    monkeypatch.setattr(peer, "do_AtomicReadFileRequest", read)
    reason = (
        "ending the backup session"
        if mode == "end"
        else ("File 11" if mode == "abort" else "File 12")
    )
    with pytest.raises(ValueError, match=reason):
        await service.capture(
            **target, operation_id="bounded-file-budget", recover_missing_backup_reads=True
        )
    if mode == "abort":
        assert calls == [11]
    if mode == "second-file":
        assert calls.count(11) >= 2 and calls.count(12) == 1
    assert [e for e in peer.events if e[0] != "read"] == [
        ("state", "start-backup"),
        ("state", "end-backup"),
    ]
    assert not service.storage.captures() and not service.storage.receipts()
    assert not bacnet.lock.locked() and not bacnet.app.asap.clientTransactions


@pytest.mark.parametrize("mode", ["default", "recover", "per-read", "total", "ignored", "negative"])
async def test_metadata_budget_and_ownership(native_link, monkeypatch, mode):
    peer, bacnet, _, service, target = native_link
    original = service.path._read_once
    missing = []

    async def read(session, obj, prop, index):
        if (
            mode == "total"
            and prop not in missing
            or prop == "object-name"
            and (not missing or mode == "per-read")
        ):
            missing.append(prop)
            if mode == "ignored":
                session["ignored_router_packets"] = 1
            if mode == "negative":
                raise ValueError("rejected property")
            raise TimeoutError
        return await original(session, obj, prop, index)

    monkeypatch.setattr(service.path, "_read_once", read)
    options = dict(**target, operation_id="limited-backup")
    if mode != "default":
        options["recover_missing_backup_reads"] = True
    if mode == "recover":
        result = await service.capture(**options)
        (item,) = result["read_recovery"]["properties"]
        assert item["object"] == target["device"] and item["property"] == "object-name"
        assert item["at"] and not result["read_recovery"]["files"]
        assert len(missing) == 1
        ordinary = await service.capture(**target, operation_id="ordinary-backup")
        assert "read_recovery" not in ordinary
    else:
        with pytest.raises((TimeoutError, ValueError)):
            await service.capture(**options)
        assert len(missing) == {"per-read": 3, "total": 5}.get(mode, 1)
        assert not peer.events and not service.storage.captures()
    assert not bacnet.lock.locked()
