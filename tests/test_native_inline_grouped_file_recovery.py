"""Exercise both grouped transfer routes against an isolated authenticated protocol peer."""

import pytest
from bms_tool import native_inline_grouped as grouped
from bms_tool import native_inline_grouped_valve as valve
from bms_tool.device_details import DeviceDetailsRequest
from bms_tool.native_applications import _confirmed_restore
from bms_tool.property_evidence import PropertyEvidence
from pydantic import ValidationError

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_grouped_valve import check_grouped_activation
from .test_native_observation_file import lose_file_reply


@pytest.mark.parametrize("module", [grouped, valve])
def test_missing_verification_reply_is_a_strict_per_transfer_option(module):
    model = grouped.GroupedApply if module is grouped else valve.ValveApply
    fields = {
        "token": "a" * 32,
        "review_sha256": "f" * 64,
        "operation_id": "test-verification",
        "application_transfer_confirmed": True,
        module.CONFIRMATION: True,
    }
    assert model(**fields).recover_missing_file_reply is False
    assert model(**fields, recover_missing_file_reply=True).recover_missing_file_reply is True
    for invalid in (1, "true", None, {}, []):
        with pytest.raises(ValidationError):
            model(**fields, recover_missing_file_reply=invalid)
    with pytest.raises(ValidationError):
        model(**fields, additional_attempts=1)


@pytest.mark.parametrize("events", ["", "a", "b", "ba", "aab", "abb", "ab", "axb"])
def test_only_one_ordered_pair_of_acknowledgements_qualifies(events):
    names = {"a": "application-file-acknowledged", "b": "ack-end-restore", "x": "other"}
    data = {"events": [{"stage": names[k]} for k in events]}
    assert _confirmed_restore(data) == (events in {"ab", "axb"})


async def test_recover_a_single_unanswered_read_after_each_grouped_transfer(
    native_link, monkeypatch
):
    peer, _, _, service, _ = native_link
    run = service.apply_reviewed
    read = peer.do_AtomicReadFileRequest
    verified = []

    async def apply(request, *args, **kwargs):
        kind = kwargs.get("inline_kind")
        if kind not in (grouped.KIND, valve.KIND):
            return await run(request, *args, **kwargs)
        assert request.recover_missing_file_reply is False
        opted_in = type(request)(**{**request.model_dump(), "recover_missing_file_reply": True})
        mark = len(peer.events)
        lost = []
        wanted = 3 if kind == grouped.KIND else 11

        async def miss_once(packet):
            file_id = int(packet.fileIdentifier[1])
            offset = int(packet.accessMethod.streamAccess.fileStartPosition)
            if (
                ("state", "end-restore") in peer.events[mark:]
                and file_id == wanted
                and not lost
                and (wanted != 3 or offset > 0)
            ):
                lost.append((file_id, offset, packet.apduInvokeID))
                await lose_file_reply(peer, patch, read, packet)
                return
            await read(packet)

        with monkeypatch.context() as patch:
            patch.setattr(peer, "do_AtomicReadFileRequest", miss_once)
            receipt = await run(opted_in, *args, **kwargs)
        result = receipt["result"]
        assert not receipt["pending"] and result["status"] == "verified", result
        assert receipt["intent"]["recover_missing_file_reply"] is True
        assert result["protocol_accepted"] and _confirmed_restore(receipt)
        assert result["file_read_recovery"]["maximum_extra_reads"] == 1
        (retry,) = result["file_read_recovery"]["attempts"]
        assert lost == [(retry["file"], retry["offset"], retry["original_invoke_id"])]
        assert retry["verified"] and retry["bytes"] > 0
        assert retry["additional_invoke_id"] != retry["original_invoke_id"]
        assert retry["reason"] == "local-no-response"
        events = peer.events[mark:]
        for action in ("start-restore", "end-restore"):
            assert events.count(("state", action)) == 1
        for action in ("start-backup", "end-backup"):
            assert events.count(("state", action)) == 2
        assert result["native_sha256"] == result["expected_native_sha256"]
        assert service.storage.receipt(receipt["intent"]["id"]) == receipt
        verified.append(kind)
        return receipt

    monkeypatch.setattr(service, "apply_reviewed", apply)
    await check_grouped_activation(native_link, monkeypatch, "alternating-pulses")
    assert verified == [grouped.KIND, valve.KIND]


@pytest.mark.parametrize("recover", [False, True])
async def test_verification_read_budget_is_shared_by_all_three_files(
    native_link, monkeypatch, recover
):
    peer, _, _, service, target = native_link
    read = peer.do_AtomicReadFileRequest
    drops = []
    attempts = []

    async def lose(packet):
        file_id = int(packet.fileIdentifier[1])
        if file_id in (11, 3) and file_id not in drops:
            drops.append(file_id)
            await lose_file_reply(peer, monkeypatch, read, packet)
            return
        await read(packet)

    monkeypatch.setattr(peer, "do_AtomicReadFileRequest", lose)
    options = DeviceDetailsRequest(**target)
    async with service.path._path(options) as session:
        PropertyEvidence.pin(session, options.router)
        missed_file = 3 if recover else 11
        with pytest.raises(
            ValueError,
            match=f"Backup File {missed_file} read failed at byte offset 0: TimeoutError",
        ):
            await service.capture_session(
                options, session, file_recovery=attempts if recover else None
            )
    assert drops == ([11, 3] if recover else [11])
    assert len(attempts) == int(recover)
    if recover:
        assert attempts[0]["file"] == 11 and attempts[0]["verified"]
    assert [item for item in peer.events if item[0] == "state"] == [
        ("state", "start-backup"),
        ("state", "end-backup"),
    ]
