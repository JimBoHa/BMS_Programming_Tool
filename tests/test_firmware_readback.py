"""Real BACnet/IP packets on an isolated authored peer. No installed controller images."""

import hashlib

import pytest
from bacpypes3.apdu import AtomicReadFileACK, ReadPropertyACK
from bacpypes3.basetypes import (
    AtomicReadFileACKAccessMethodChoice,
    AtomicReadFileACKAccessMethodStreamAccess,
    DateTime,
    TimeStamp,
)
from bacpypes3.constructeddata import Any
from bacpypes3.primitivedata import Boolean, CharacterString, Enumerated, Unsigned
from bms_tool.firmware_readback import verify_backup_images

from .test_firmware_package import device, package
from .test_moi_parameters import parameters_source
from .test_native_applications import native_link as native_link
from .test_native_firmware_review import capture


async def prepare(link, tmp_path, monkeypatch, mode):
    peer, _, _, native, target = link
    peer.metadata["firmware-revision"] = "3.2.1.0"
    peer.files = dict(zip((3, 11, 12), parameters_source(cid=194, versions=(68, 65)), strict=True))
    backup = tmp_path / "new.zip"
    backup.write_bytes(await capture(link, "prior-capture"))
    images = {1: b"test boot", 2: b"test main"}
    file = tmp_path / "package.zip"
    members = device()
    if mode == "long":
        _, definition, _, main = members
        images[2] = members[main] = bytes(range(251)) * 4
        members[definition] = members[definition].replace(b'limit="20"', b'limit="1024"')
    file.write_bytes(package(members))
    events = []
    original = peer.do_ReadPropertyRequest

    async def prop(request):
        key = str(request.propertyIdentifier)
        oid = request.objectIdentifier
        if oid[0] == 10 and oid[1] in images:
            number = int(oid[1])
            labels = {1: "Boot", 2: "Main"}
            values = {
                "object-name": CharacterString(f"Group/Backup_{labels[number]}"),
                "file-size": Unsigned(
                    0 if mode == "empty" and number == 2 else len(images[number])
                ),
                "read-only": Boolean(mode != "writable"),
                "file-type": CharacterString(".bin"),
                "file-access-method": Enumerated(1),
            }
            value = values[key]
        elif key == "time-of-device-restart":
            value = TimeStamp(dateTime=DateTime("2026-01-01 00:00:00"))
        elif key == "backup-and-restore-state":
            value = Enumerated(int(mode == "busy"))
        elif key == "database-revision":
            value = Unsigned(2 if mode == "changed" and events else 1)
        else:
            return await original(request)
        await peer.response(
            ReadPropertyACK(
                context=request,
                objectIdentifier=oid,
                propertyIdentifier=request.propertyIdentifier,
                propertyValue=Any(value),
            )
        )

    async def read(request):
        no = int(request.fileIdentifier[1])
        events.append(no)
        data = images[no]
        if mode == "mismatch" and no == 2:
            data = b"x" + data[1:]
        access = request.accessMethod.streamAccess
        offset = int(access.fileStartPosition)
        count = int(access.requestedOctetCount)
        data = data[offset : offset + count]
        if mode == "interrupted":
            return
        await peer.response(
            AtomicReadFileACK(
                context=request,
                endOfFile=offset + len(data) == len(images[no]),
                accessMethod=AtomicReadFileACKAccessMethodChoice(
                    streamAccess=AtomicReadFileACKAccessMethodStreamAccess(
                        fileStartPosition=offset, fileData=data
                    )
                ),
            )
        )

    monkeypatch.setattr(peer, "do_ReadPropertyRequest", prop)
    monkeypatch.setattr(peer, "do_AtomicReadFileRequest", read)
    peer.events.clear()
    if mode == "different":
        peer.metadata["object-name"] = "other controller"
    return (
        native,
        events,
        dict(
            package=file,
            expected_sha256=hashlib.sha256(file.read_bytes()).hexdigest(),
            backup=backup,
            operation_id="test-image-check",
            **target,
        ),
    )


async def test_actual_file_reads_no_backup_or_restore(native_link, tmp_path, monkeypatch):
    native, events, args = await prepare(native_link, tmp_path, monkeypatch, "ok")
    result = await verify_backup_images(native, **args)
    assert events == [1, 2] and not native_link[0].events
    assert not native.active and not native.has_pending()
    assert result["matched_backup_files"]["boot"]["bytes"] == 9
    assert not result["active_flash_verified"] and not result["restart_verified"]
    assert not result["field_transfer_enabled"] and not result["vendor_signature_verified"]


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("empty", []),
        ("busy", []),
        ("different", []),
        ("writable", []),
        ("mismatch", [1, 2]),
        ("interrupted", [1]),
        ("changed", [1]),
        ("address", []),
        ("digest", []),
    ],
)
async def test_invalid_or_inconclusive_readback(native_link, tmp_path, monkeypatch, mode, expected):
    native, events, args = await prepare(native_link, tmp_path, monkeypatch, mode)
    if mode == "address":
        args["device"] = "device,5"
    if mode == "digest":
        args["expected_sha256"] = "0" * 64
    with pytest.raises(ValueError):
        await verify_backup_images(native, **args)
    assert events == expected and not native_link[0].events
    assert not native.active and not native.has_pending()


async def test_full_main_image_requires_all_chunks(native_link, tmp_path, monkeypatch):
    native, events, args = await prepare(native_link, tmp_path, monkeypatch, "long")
    report = await verify_backup_images(native, **args)
    assert events == [1, 2, 2, 2]
    assert report["matched_backup_files"]["main"]["bytes"] == 1004
    assert not native_link[0].events
