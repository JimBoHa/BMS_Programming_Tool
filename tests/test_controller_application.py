"""Authored native application bytes and actual UDP File transfers; no site data."""

import asyncio
import gzip

import pytest
from bacpypes3.errors import ExecutionError
from bacpypes3.primitivedata import CharacterString, ObjectIdentifier, Real, Unsigned
from bms_tool.controller_application import ApplicationReadRequest, ControllerApplication
from bms_tool.moi_application import MoiApplication

from .test_bacnet_files import link as link


async def test_extended_read_keeps_one_application_bound_to_its_file(link):
    server, connector, files, target = link
    server.payload = authored_application()
    server.stream.fileSize = len(server.payload)
    server.stream.fileType = ".moi"
    original = server.do_AtomicReadFileRequest

    async def delayed(request):
        await asyncio.sleep(0.23)
        await original(request)

    server.do_AtomicReadFileRequest = delayed
    service = ControllerApplication(connector, connector.store, files)
    file = str(server.stream.objectIdentifier)
    before = files.status()
    with pytest.raises(ValueError, match="timed out"):
        await service.read_application(target, file_object=file)
    assert not service.captures(target)
    await asyncio.sleep(0.25)
    result = await service.read_application(
        {**target, "extended_file_read": True}, file_object=file
    )
    assert result["status"] == "read" and result["identity_verified"]
    assert result["receipt"]["bytes"] == len(server.payload)
    assert result["file_read_limits"] == {"request_seconds": 6, "operation_seconds": 360}
    assert all(
        request.fileIdentifier == server.stream.objectIdentifier
        for request in server.atomic_requests
    )
    assert files.status() == before
    assert not connector.app._requests and not connector.lock.locked()
    with pytest.raises(ValueError, match="timed out"):
        await service.read_application(target, file_object=file)
    await asyncio.sleep(0.25)
    assert len(service.captures(target)) == 1


@pytest.mark.parametrize("bad", [1, 0, "false", "true", None])
async def test_extended_file_option_is_strict(bad, link):
    server, _, _, target = link
    with pytest.raises(ValueError, match="extended_file_read"):
        ApplicationReadRequest(
            **target, file_object=str(server.stream.objectIdentifier), extended_file_read=bad
        )
    assert not server.all_requests


async def test_extended_read_requires_explicit_file_and_rechecks_metadata(link):
    server, connector, files, target = link
    server.payload = authored_application()
    server.stream.fileSize = len(server.payload)
    server.stream.fileType = ".moi"
    file = str(server.stream.objectIdentifier)
    service = ControllerApplication(connector, connector.store, files)
    extended = {**target, "extended_file_read": True}
    with pytest.raises(ValueError, match="Select a specific application"):
        await service.read_application(extended)
    assert not server.atomic_requests
    wrong = await service.read_application(extended, file_object="file,521")
    assert wrong["status"] == "format_unavailable" and not server.atomic_requests
    original = server.do_AtomicReadFileRequest

    async def changed(request):
        await original(request)
        server.stream.objectName = "Changed while reading"

    server.do_AtomicReadFileRequest = changed
    with pytest.raises(ValueError, match="metadata.*changed"):
        await service.read_application(extended, file_object=file)
    with pytest.raises(ValueError, match="extended_file_read"):
        service.captures(extended)
    assert not service.captures(target)
    assert not connector.lock.locked() and not connector.app._requests


async def test_selected_file_deadline_expires_during_a_missing_page(link, monkeypatch):
    server, connector, files, target = link
    server.payload = authored_application()
    server.stream.fileSize = len(server.payload)
    server.stream.fileType = ".moi"
    original_timeout = asyncio.timeout
    deadlines = {}

    def track(seconds):
        deadline = original_timeout(seconds)
        if seconds in (360, 485):
            deadlines[seconds] = deadline
        return deadline

    monkeypatch.setattr(asyncio, "timeout", track)
    server.drop = True
    original = server.do_AtomicReadFileRequest

    async def expire(request):
        await original(request)
        deadlines[360].reschedule(asyncio.get_running_loop().time())

    server.do_AtomicReadFileRequest = expire
    service = ControllerApplication(connector, connector.store, files)
    with pytest.raises(ValueError, match="timed out after 0 bytes during file data"):
        await service.read_application(
            {**target, "extended_file_read": True},
            file_object=str(server.stream.objectIdentifier),
        )
    assert deadlines[360].expired() and not deadlines[485].expired()
    assert len(server.atomic_requests) == 1
    assert not service.captures(target)
    assert not connector.lock.locked() and not connector.app._requests


async def test_extended_read_cancellation_leaves_no_capture_or_pending_exchange(link):
    server, connector, files, target = link
    server.payload = authored_application()
    server.stream.fileSize = len(server.payload)
    server.stream.fileType = ".moi"
    file = str(server.stream.objectIdentifier)
    server.drop = True
    waiting = asyncio.Event()
    original = server.do_AtomicReadFileRequest

    async def dropped(request):
        await original(request)
        waiting.set()

    server.do_AtomicReadFileRequest = dropped
    service = ControllerApplication(connector, connector.store, files)
    job = asyncio.create_task(
        service.read_application({**target, "extended_file_read": True}, file_object=file)
    )
    try:
        await asyncio.wait_for(waiting.wait(), 5)
        assert connector.lock.locked()
    finally:
        job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await job
    assert len(server.atomic_requests) == 1
    assert not service.captures(target)
    assert not connector.lock.locked() and not connector.app._requests
    server.drop = False
    result = await service.read_application(target, file_object=file)
    assert "file_read_limits" not in result
    assert "file_read_limits" not in result["receipt"]


def encoded(value):
    return bytes(value.encode().encode().pduData)


def native_record(cid, instance, props):
    body = bytearray()
    for pid, value in props:
        raw = pid.to_bytes(max(1, (pid.bit_length() + 7) // 8), "big")
        body.extend(bytes([8 | len(raw)]) + raw + b"\x2e" + value + b"\x2f")
    return (
        cid.to_bytes(2, "little")
        + b"\x02\x00\x0e\x1c"
        + ((cid << 22) | instance).to_bytes(4, "big")
        + b"\x0f\x1e"
        + body
        + b"\x1f"
    )


def authored_application(*, root="site/575_1", target=1, order=(0, 1), identities=True):
    blocks = [(526, "analog-value", 10), (527, "analog-value", 11)]
    root_record = native_record(
        575,
        1,
        [
            (32527, encoded(CharacterString(root))),
            (75, encoded(ObjectIdentifier((575, 1)))),
            (2390, encoded(CharacterString("Authored field sequence"))),
            (
                3375,
                b"".join(
                    encoded(ObjectIdentifier((kind, instance))) for _, kind, instance in blocks
                ),
            ),
            (3117, b"".join(encoded(Unsigned(index)) for index in order)),
            (
                3118,
                b"\x3e"
                + b"".join(encoded(Unsigned(value)) for value in [0, 85, target, 7000])
                + b"\x3f",
            ),
        ],
    )
    records = [root_record]
    for index, (cid, kind, instance) in enumerate(blocks):
        records.append(
            native_record(
                cid,
                instance,
                [
                    (32527, encoded(CharacterString(f"{root}.2_{instance}"))),
                    (
                        75,
                        encoded(ObjectIdentifier((kind, instance if identities else instance + 3))),
                    ),
                    (2390, encoded(CharacterString(f"Actual native block {index + 1}"))),
                    (3113, encoded(Real(23.5 + index))),
                    (65000, b"\x4e\x21\x01\x4f"),
                ],
            )
        )
    return gzip.compress(b"\x02\x00MOI\x00" + b"".join(records), mtime=0)


@pytest.mark.parametrize("root", ["alpha/575_1", "unlisted-family/575_1", "other-site/575_1"])
def test_real_recorded_fields_supply_graph_without_controller_model(root):
    app = MoiApplication(authored_application(root=root))
    summary = app.summary()
    assert summary["record_count"] == 3 and not summary["errors"]
    assert summary["capabilities"] == {
        "logic_read": True,
        "logic_write": False,
        "native_compile": False,
        "record_inspection": True,
    }
    graph = app.diagram(root)
    assert graph["read_only"] and not graph["native_layout"]
    assert [block["object"] for block in graph["blocks"]] == ["analog-value,10", "analog-value,11"]
    assert graph["connections"] == [
        {
            "index": 0,
            "source_ref": root + ".2_10",
            "source_port": 85,
            "target_ref": root + ".2_11",
            "target_port": 7000,
        }
    ]
    props = {prop["id"]: prop for prop in graph["blocks"][0]["properties"]}
    assert props[3113]["scalar"]["value"] == 23.5
    assert props[65000]["scalar"] is None and len(props[65000]["encoded_sha256"]) == 64


@pytest.mark.parametrize("changes", [{"target": 8}, {"order": (0, 0)}, {"identities": False}])
def test_unrecognized_graph_identity_or_structure_never_becomes_a_guessed_diagram(changes):
    app = MoiApplication(authored_application(**changes))
    assert app.summary()["diagrams"] == []
    assert app.summary()["errors"] and not app.summary()["capabilities"]["logic_read"]


@pytest.mark.parametrize(
    "raw",
    [
        b"not an application",
        gzip.compress(b"wrong format", mtime=0),
        authored_application() + b"trailing",
        gzip.compress(b"x" * (8 * 1024 * 1024 + 1), mtime=0),
    ],
    ids=[
        "plain-unrecognized",
        "compressed-unrecognized",
        "trailing-application-bytes",
        "expanded-size-limit",
    ],
)
def test_bad_or_excessive_native_files_are_rejected(raw):
    with pytest.raises(ValueError):
        MoiApplication(raw)


@pytest.mark.parametrize("extension", [".moi", ".MoZ"])
async def test_application_is_acquired_from_actual_file_and_cannot_be_reused_for_another_target(
    link,
    extension,
):
    server, connector, files, target = link
    server.payload = authored_application()
    server.stream.fileSize = len(server.payload)
    server.stream.fileType = extension
    server.stream.objectName = "Controller/Archive"
    service = ControllerApplication(connector, connector.store, files)
    result = await service.read_application(target)
    assert result["status"] == "read" and result["identity_verified"]
    assert result["application"]["diagrams"][0]["name"] == "Authored field sequence"
    operations = result["operation_capabilities"]
    assert operations["source"]["sha256"] == result["receipt"]["sha256"]
    assert operations["source"]["capture_id"] == result["receipt"]["id"]
    assert operations["source"]["device_identity"]["vendor-identifier"] == 999
    assert not operations["can_apply"] and not operations["field_actions"]
    capture = result["receipt"]["id"]
    assert service.captures(target)[0]["id"] == capture
    graph = service.diagram({**target, "capture_id": capture, "ref": "site/575_1"})
    assert graph["diagram"]["blocks"][0]["name"] == "Actual native block 1"
    assert service.capture({**target, "capture_id": capture})["identity_verified"] is False
    wrong = {**target, "address": "127.0.0.1:49999", "capture_id": capture}
    with pytest.raises(ValueError, match="different controller"):
        service.capture(wrong)
    with pytest.raises(ValueError, match="different controller"):
        service.diagram({**wrong, "ref": "site/575_1"})
    assert server.atomic_requests and not connector.app._requests


@pytest.mark.parametrize("extension", [".moi", ".moz"])
async def test_application_file_discovery_works_when_optional_configuration_files_is_absent(
    link, extension
):
    server, connector, files, target = link
    server.payload = authored_application()
    server.stream.fileSize = len(server.payload)
    server.stream.fileType = extension
    original = server.do_ReadPropertyRequest

    async def without_optional_property(request):
        if str(request.propertyIdentifier) == "configuration-files":
            raise ExecutionError(errorClass="property", errorCode="unknown-property")
        await original(request)

    server.do_ReadPropertyRequest = without_optional_property
    service = ControllerApplication(connector, connector.store, files)
    result = await service.read_application(target)
    assert result["application"]["capabilities"]["logic_read"]
    assert result["receipt"]["discovery_source"] == "object-list"
    assert result["receipt"]["configuration_files_supported"] is False
    assert result["receipt"]["advertised_files"] == ["file,31", "file,32"]


@pytest.mark.parametrize(
    "payload",
    [b"not a tagged application", gzip.compress(b"wrong format", mtime=0)],
    ids=["plain-mislabeled-moz", "compressed-mislabeled-moz"],
)
async def test_moz_filename_never_substitutes_for_recognized_content_and_originals_survive(
    link, payload
):
    server, connector, files, target = link
    server.payload = payload
    server.stream.fileSize = len(payload)
    server.stream.fileType = ".moz"
    service = ControllerApplication(connector, connector.store, files)
    with pytest.raises(ValueError, match="No installed reader recognized"):
        await service.read_application(target)
    retained = files.captures()
    assert len(retained) == 1
    receipt, raw = files.capture_data(retained[0]["id"])
    assert raw == payload and receipt["metadata"]["file_type"] == ".moz"


async def test_mixed_moi_and_moz_candidates_require_an_explicit_file_selection(link):
    server, connector, files, target = link
    server.payload = authored_application()
    server.stream.fileSize = len(server.payload)
    server.stream.fileType = ".moi"
    server.record.fileType = ".moz"
    service = ControllerApplication(connector, connector.store, files)
    offered = await service.read_application(target)
    assert offered["status"] == "select_application"
    assert {item["object_id"] for item in offered["files"]} == {"file,31", "file,32"}
    assert not server.atomic_requests
    result = await service.read_application(target, file_object="file,31")
    assert result["status"] == "read" and result["receipt"]["target"]["object_id"] == "file,31"
