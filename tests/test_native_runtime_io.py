"""Authored factory saved identities, local I/O copies and an owned UDP peer."""

import copy
import gzip
import struct
import types

import pytest
from bacpypes3.apdu import ReadPropertyACK
from bacpypes3.basetypes import PriorityArray, PriorityValue, StatusFlags
from bacpypes3.constructeddata import Any
from bacpypes3.errors import ExecutionError
from bacpypes3.pdu import PDUData
from bacpypes3.primitivedata import (
    Boolean,
    CharacterString,
    Enumerated,
    ObjectIdentifier,
    TagList,
    Unsigned,
)
from bms_tool.moi_identity import MoiIdentity, sha
from bms_tool.moi_parameters import ParameterApplication
from bms_tool.mstp import header_crc
from bms_tool.native_inputs import raw_property
from bms_tool.native_runtime_io import compile_io, effective_source
from bms_tool.native_runtime_io_transfer import IOApply, IOReadback, IOReview, RuntimeIOOperations

from .test_controller_application import encoded, native_record
from .test_native_applications import native_link as native_link


def source(
    *,
    compressed=False,
    saved_id=5136,
    input_slot=1,
    output_slot=4,
    acs=66,
    saved_versions=(),
    root_id=1,
    root_name="CVM",
    save_name=True,
):
    def record(cid, instance, props):
        return native_record(cid, instance, [(k, encoded(v)) for k, v in props])

    root = record(
        194,
        root_id,
        [
            (32527, CharacterString("8-1")),
            (75, ObjectIdentifier((8, root_id))),
            (2390, CharacterString(root_name)),
            (70, CharacterString("M4-CVM03050-0")),
            (4128, Unsigned(acs)),
            (4129, Unsigned(65)),
        ],
    )
    inp = record(
        240,
        1019,
        [
            (32527, CharacterString("8-1/0_1019")),
            (75, ObjectIdentifier((0, 1019))),
            (2390, CharacterString("DA-T")),
            (31, CharacterString(f"UI IN{input_slot}")),
            (519, Unsigned(input_slot)),
        ],
    )
    out = record(
        239,
        2045,
        [
            (32527, CharacterString("8-1/4_2045")),
            (75, ObjectIdentifier((4, 2045))),
            (2390, CharacterString("SF-C")),
            (
                31,
                CharacterString(
                    f"CO OUT{output_slot - 3}" if output_slot > 3 else f"BO OUT{output_slot}"
                ),
            ),
            (990, Unsigned(output_slot)),
            (518, Enumerated(0)),
            (65001, CharacterString("keep opaque output field")),
        ],
    )
    footer = record(127, 1, [(65000, CharacterString("preserve complete unknown graph"))])
    records = [root, inp, out, footer]
    app = struct.pack("<6sHHI", b"\x02\x00MOI\x00", 194, 1, len(records))
    app += b"".join(struct.pack("<H", len(r) + 2) + r for r in records)
    dynamic = ((8 << 22) | saved_id).to_bytes(4, "big")
    dynamic += bytes([header_crc(dynamic) ^ 255])

    def row(pid, datatype, payload, flags):
        body = (
            ((8 << 22) | 1).to_bytes(4, "big")
            + pid.to_bytes(2, "big")
            + bytes([flags, datatype])
            + (194).to_bytes(2, "big")
            + payload
            + b"\x12\x34"
        )
        return (len(body) + 2).to_bytes(2, "big") + body

    static = row(75, 12, b"\x00\x00", 0x6F)
    for pid, version in saved_versions:
        static += row(pid, 16, len(dynamic).to_bytes(2, "big"), 0x6F)
        payload = bytes([version])
        dynamic += payload + bytes([header_crc(payload) ^ 255])
    for pid, text in [(2390, "Authored controller"), (70, "M4-CVM03050-0")]:
        if pid == 2390 and not save_name:
            continue
        static += row(
            pid, 7, b"\x1e" + encoded(CharacterString(text)) + b"\x1f" + b"\x00" * 5, 0x4F
        )
    return {3: gzip.compress(app, mtime=0) if compressed else app, 11: static, 12: dynamic}


def identity():
    return {
        "device": "device,5136",
        "vendor-identifier": 5,
        "object-name": "Authored controller",
        "model-name": "M4-CVM03050-0",
    }


def allocation():
    return dict(action="allocate-binary", object_instance=3000002, slot=2, name="SF-S")


def movement():
    return dict(action="binary-output-terminal", object_instance=2045, slot=1, expected_slot=4)


@pytest.mark.parametrize(
    "edit",
    [
        allocation(),
        dict(action="allocate-discrete-output", object_instance=50000, slot=3, name="Aux relay"),
    ],
)
def test_format_67_factory_copies_preserve_originals_and_all_existing_records(edit):
    files = source(acs=67, saved_versions=[(4128, 67), (4129, 65)], compressed=True)
    original = dict(files)
    responding = {**identity(), "firmware-revision": "11.0.2.8"}
    before, _ = effective_source(files, responding)
    output, evidence = compile_io(files, responding, edit)
    after = MoiIdentity(output)
    assert evidence["factory_identity_materialized"] and not evidence["controller_writes"]
    assert after.instance == before.instance == 5136
    assert (
        before.summary()["format_versions"]
        == after.summary()["format_versions"]
        == {"acs": 67, "dmcs": 65}
    )
    assert [r["sha256"] for r in after.records[:-1]] == [r["sha256"] for r in before.records]
    assert files == original


@pytest.mark.parametrize(
    "saved,firmware,message",
    [
        ([(4128, 67)], "11.0.2.8", "both assigned"),
        ([(4128, 66), (4129, 65)], "11.0.2.8", "format|version|identity|preserv"),
        ([(4128, 67), (4129, 65)], "unqualified", "format pair"),
    ],
)
def test_unmatched_factory_versions_are_rejected(saved, firmware, message):
    with pytest.raises(ValueError, match=message):
        effective_source(
            source(acs=67, saved_versions=saved), {**identity(), "firmware-revision": firmware}
        )


@pytest.mark.parametrize("with_saved_sensor", [False, True])
async def test_67_factory_bank_allows_local_review_and_refuses_field_review(
    io_link, with_saved_sensor
):
    peer, native, target, service = io_link
    peer.files = (
        saved_sensor_files()
        if with_saved_sensor
        else source(acs=67, saved_versions=[(4128, 67), (4129, 65)])
    )
    peer.metadata["firmware-revision"] = "11.0.2.8"
    capture = await native.capture(**target, operation_id="read-factory-io")
    original = copy.deepcopy(peer.files)
    args = {
        "restore_capture_id": capture["id"],
        "restore_snapshot_sha256": capture["snapshot_evidence_sha256"],
    }
    before = copy.deepcopy(peer.events)
    image, report = native.restore_source(args)
    recovered = MoiIdentity(image)
    assert report["profile"] == "native-retained-factory-application-source/1"
    assert report["compilation"]["files"]["3"]["sha256"] == sha(original[3])
    assert sha(image) == report["compilation"]["compiled_sha256"]
    assert recovered.instance == int(target["device"].split(",")[1])
    assert recovered.summary()["name"] == peer.metadata["object-name"]
    assert len(recovered.records) == len(MoiIdentity(original[3]).records)
    assert native.restore_source(args) == (image, report)
    with pytest.raises(ValueError, match="factory-to-custom"):
        await native.preview_snapshot_restore(
            **target, **args, operation_id="reject-factory-restore"
        )
    assert not native.plans and peer.events == before and peer.files == original
    request = IOReview(
        **target,
        operation_id="review-factory-io",
        capture_id=capture["id"],
        snapshot_sha256=capture["snapshot_evidence_sha256"],
        edit=allocation(),
    )
    assert not capture["source_identity_matches"]
    _, _, _, local = service.source(request)
    assert local["factory_identity_materialized"]
    before = list(peer.events)
    with pytest.raises(ValueError, match="offline only"):
        await service.preview(request)
    assert peer.events == before and not service.plans


@pytest.mark.parametrize(
    "firmware,acs,original_id",
    [
        ("10.0.0.2125", 66, 1),
        ("10.0.0.2125", 66, 6123),
        ("10.0.2.11", 66, 1),
        ("10.0.2.11", 66, 6123),
        ("11.0.2.8", 67, 1),
    ],
)
async def test_retained_saved_id_uses_unchanged_native_name_and_keeps_field_scope_closed(
    io_link, firmware, acs, original_id
):
    peer, native, target, _ = io_link
    peer.metadata["firmware-revision"] = firmware
    peer.files = source(
        acs=acs,
        root_id=original_id,
        root_name="Authored controller",
        save_name=False,
        saved_versions=[(4128, acs), (4129, 65)],
    )
    capture = await native.capture(**target, operation_id="capture-saved-root")
    request = {
        "restore_capture_id": capture["id"],
        "restore_snapshot_sha256": capture["snapshot_evidence_sha256"],
    }
    events = list(peer.events)
    image, proof = native.restore_source(request)
    assert (
        MoiIdentity(image).instance == 5136 and MoiIdentity(peer.files[3]).instance == original_id
    )
    assert proof["profile"] == (
        "native-retained-factory-application-source/1"
        if original_id == 1
        else "native-retained-reassigned-application-source/1"
    )
    assert not proof["can_apply"] and not proof["field_transfer_enabled"]
    with pytest.raises(ValueError, match="factory-to-custom|local inspection"):
        await native.preview_snapshot_restore(
            **target, **request, operation_id="retained-field-review"
        )
    assert peer.events == events and not native.plans


@pytest.mark.parametrize(
    "root_name,saved_id", [("Different controller", 5136), ("Authored controller", 5122)]
)
def test_reassigned_retained_source_rejects_conflicting_identity(root_name, saved_id):
    files = source(
        root_id=6123,
        root_name=root_name,
        saved_id=saved_id,
        save_name=False,
        saved_versions=[(4128, 66), (4129, 65)],
    )
    with pytest.raises(ValueError):
        effective_source(
            files, {**identity(), "firmware-revision": "10.0.0.2125"}, retained_copy=True
        )


@pytest.mark.parametrize("acs,firmware", [(66, "10.0.0.2125"), (66, "10.0.2.11"), (67, "11.0.2.8")])
async def test_reopen_output_and_contact_editors_after_device_id_assignment(io_link, acs, firmware):
    import httpx
    from bms_tool.native_runtime_io_transfer import router
    from fastapi import FastAPI

    peer, native, target, service = io_link
    peer.metadata["firmware-revision"] = firmware
    peer.files = source(
        acs=acs,
        root_id=6123,
        root_name="Authored controller",
        save_name=False,
        saved_versions=[(4128, acs), (4129, 65)],
    )
    original = dict(peer.files)
    capture = await native.capture(**target, operation_id="retain-io-source")
    assert not capture["source_identity_matches"]
    request = IOReview(
        **target,
        capture_id=capture["id"],
        snapshot_sha256=capture["snapshot_evidence_sha256"],
        operation_id="review-assigned-io",
        edit=allocation(),
    )
    events = list(peer.events)
    app = FastAPI()
    app.include_router(router(native))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        base = "/api/bacnet/controller/native-application/runtime-io"
        for route, catalog in [("output-sources", "outputs"), ("contact-sources", "contacts")]:
            listing = await client.post(f"{base}/{route}", json=target)
            assert [item["capture_id"] for item in listing.json()["sources"]] == [capture["id"]]
            view = await client.post(f"{base}/{catalog}", json=request.model_dump(exclude={"edit"}))
            view.raise_for_status()
            assert view.json()["local_review_only"]
            assert not view.json()["controller_queries"] and not view.json()["controller_writes"]

    _, _, image, compiled = service.source(request)
    assert MoiIdentity(image).instance == int(target["device"].split(",")[1])
    assert compiled["original_identity"]["instance"] == 6123
    assert compiled["effective_identity"]["instance"] == MoiIdentity(image).instance
    with pytest.raises(ValueError, match="offline only"):
        await service.preview(request)
    assert peer.events == events and peer.files == original and not service.plans


@pytest.mark.parametrize(
    "saved_number,versions",
    [(5137, [(4128, 66), (4129, 65)]), (5136, [(4129, 65)]), (5136, [(4128, 67), (4129, 65)])],
)
def test_reassigned_io_requires_the_saved_id_and_both_matching_format_versions(
    saved_number, versions
):
    files = source(
        root_id=6123,
        root_name="Authored controller",
        save_name=False,
        saved_id=saved_number,
        saved_versions=versions,
    )
    with pytest.raises(ValueError):
        compile_io(files, {**identity(), "firmware-revision": "10.0.0.2125"}, allocation())


@pytest.mark.parametrize("compressed", [False, True])
@pytest.mark.parametrize("edit", [allocation(), movement()])
def test_saved_effective_identity_and_exact_unrelated_record_preservation(compressed, edit):
    files = source(compressed=compressed)
    before, proof = effective_source(files, identity())
    assert proof["factory_identity_materialized"] is True
    assert before.instance == 5136 and before.summary()["name"] == "Authored controller"
    output, report = compile_io(files, identity(), edit)
    after = MoiIdentity(output)
    assert report["all_other_effective_records_preserved"] and not report["graph_wires_changed"]
    if edit["action"] == "allocate-binary":
        assert len(after.records) == 5
        added = after.records[-1]
        assert added["class_id"] == 242
        assert after.reader.scalar(added, 75) == "binary-input,3000002"
        assert after.reader.scalar(added, 519) == 2 and after.reader.scalar(added, 84) == 0
        assert after.reader.scalar(added, 2390) == "SF-S"
    else:
        assert len(after.records) == 4
        changed = after.records[2]
        assert (
            after.reader.scalar(changed, 990) == 1 and after.reader.scalar(changed, 31) == "BO OUT1"
        )
        assert after.reader.scalar(changed, 65001) == "keep opaque output field"
    assert files[3] == source(compressed=compressed)[3]


@pytest.mark.parametrize(
    "kind",
    [
        "crc",
        "identity",
        "name",
        "missing-saved-identity",
        "occupied-input",
        "occupied-output",
        "wrong-old-slot",
        "unknown-model",
    ],
)
def test_unsupported_or_stale_sources_have_no_copy_authority(kind):
    files = source()
    actual = identity()
    edit = allocation()
    if kind == "crc":
        files[12] = files[12][:-1] + bytes([files[12][-1] ^ 1])
    elif kind == "identity":
        actual["device"] = "device,5137"
    elif kind == "name":
        actual["object-name"] = "Different"
    elif kind == "missing-saved-identity":
        files[11] = files[11][16:]
        files[12] = b"\x00"
    elif kind == "occupied-input":
        edit["slot"] = 1
    elif kind == "occupied-output":
        files = source(output_slot=1)
        edit = movement()
    elif kind == "wrong-old-slot":
        edit = movement()
        edit["expected_slot"] = 5
    elif kind == "unknown-model":
        actual["model-name"] = "OTHER"
    with pytest.raises(ValueError):
        compile_io(files, actual, edit)


def test_object_identifier_storage_does_not_relax_ordinary_identity_preservation():
    files = source()
    with pytest.raises(ValueError, match="header|identity"):
        ParameterApplication(files[3], files[11], files[12]).compile()
    effective, _ = effective_source(files, identity())
    output, _ = ParameterApplication(effective.source, files[11], files[12]).compile()
    assert MoiIdentity(output).instance == 5136


@pytest.fixture
async def io_link(native_link, monkeypatch):
    peer, _, _, native, target = native_link
    files = source()
    app, _ = effective_source(files, identity())
    peer.files = {**files, 3: app.source}
    peer.selector_value = 1
    peer.selector_label = "Custom Application"
    peer.metadata["model-name"] = "M4-CVM03050-0"
    peer.metadata["firmware-revision"] = "10.0.0.2125"
    peer.next_input = 3000002
    peer.io_fault = ""
    original = peer.do_ReadPropertyRequest

    async def read(self, request):
        oid, pid = request.objectIdentifier, int(request.propertyIdentifier)
        if int(oid[0]) == 8 and pid == 32527:
            value = Any(CharacterString("8-1"))
        elif int(oid[0]) == 8 and pid in (4128, 4129) and hasattr(self, "live_format"):
            value = Any(Unsigned(self.live_format[pid - 4128]))
        elif oid == ObjectIdentifier("multi-state-value,1000"):
            if getattr(self, "selector_absent", False):
                if self.io_fault == "selector-property":
                    raise ExecutionError(errorClass="property", errorCode="unknown-property")
                raise ExecutionError(errorClass="object", errorCode="unknown-object")
            if pid == 77:
                value = Any(CharacterString("8-1/Preloaded App Loader.App Selector"))
            elif pid == 85:
                value = Any(Unsigned(self.selector_value))
            elif pid == 110 and request.propertyArrayIndex == 1:
                value = Any(CharacterString(self.selector_label))
            else:
                raise ExecutionError(errorClass="property", errorCode="unknown-property")
        elif int(oid[0]) == 8 and pid == 787:
            value = Any(Unsigned(self.next_input))
        elif int(oid[0]) == 4 and pid == 87:
            value = Any(PriorityArray([PriorityValue(null=()) for _ in range(16)]))
        elif int(oid[0]) in (3, 4):
            app, _ = effective_source(
                self.files,
                {"device": f"device,{self.instance}", **self.metadata},
                retained_copy=True,
            )
            record = next((r for r in app.records if app.reader.scalar(r, 75) == str(oid)), None)
            if record is None:
                if self.io_fault == "silent-absence":
                    return
                if self.io_fault == "property-error":
                    raise ExecutionError(errorClass="property", errorCode="unknown-property")
                raise ExecutionError(errorClass="object", errorCode="unknown-object")
            raw = raw_property(app, record, 2390 if pid == 77 else pid)
            if int(oid[0]) == 3 and pid in (85, 103, 111, 81):
                polarity = app.reader.scalar(record, 84)
                if polarity is None:
                    polarity = getattr(self, "implicit_polarity", 0)
                closed = getattr(self, "contact_terminals", {}).get(
                    app.reader.scalar(record, 519), 0
                )
                value = Any(
                    {
                        85: Enumerated(closed ^ polarity),
                        103: Enumerated(0),
                        111: StatusFlags([0, 0, 0, 0]),
                        81: Boolean(getattr(self, "contact_oos", False)),
                    }[pid]
                )
            elif (
                int(oid[0]) == 3
                and pid == 84
                and (raw is None or getattr(self, "contact_polarity_override", None) is not None)
            ):
                value = Any(
                    Enumerated(
                        getattr(self, "contact_polarity_override", None)
                        if getattr(self, "contact_polarity_override", None) is not None
                        else getattr(self, "implicit_polarity", 0)
                    )
                )
            elif raw is None:
                raise ExecutionError(errorClass="property", errorCode="unknown-property")
            else:
                value = Any(TagList.decode(PDUData(raw[:-1])))
            if self.io_fault == "wrong-publication" and pid in (519, 990):
                value = Any(Unsigned(3))
        else:
            return await original(request)
        await self.response(
            ReadPropertyACK(
                context=request,
                objectIdentifier=oid,
                propertyIdentifier=request.propertyIdentifier,
                propertyArrayIndex=request.propertyArrayIndex,
                propertyValue=value,
            )
        )

    peer.do_ReadPropertyRequest = types.MethodType(read, peer)
    monkeypatch.setattr("bms_tool.native_runtime_io_transfer.RESTORE_PREPARATION_SECONDS", 0.03)
    yield peer, native, target, RuntimeIOOperations(native)


async def review(link, edit=None):
    peer, native, target, service = link
    capture = await native.capture(**target, operation_id="capture-runtime-io")
    request = IOReview(
        **target,
        operation_id="review-runtime-io",
        capture_id=capture["id"],
        snapshot_sha256=capture["snapshot_evidence_sha256"],
        edit=edit or allocation(),
    )
    return request, await service.preview(request)


def confirm(plan, **changes):
    return IOApply(
        token=plan["token"],
        review_sha256=plan["review_sha256"],
        local_io_testing_confirmed=True,
        application_transfer_confirmed=True,
        **changes,
    )


def install_active_firmware(peer, firmware):
    peer.metadata["firmware-revision"] = firmware
    if firmware == "12.0.2.11":
        peer.live_format = (68, 65)
        peer.selector_absent = True
        peer.files = source(
            compressed=True,
            acs=68,
            root_id=peer.instance,
            root_name=peer.metadata["object-name"],
            saved_versions=[(4128, 68), (4129, 65)],
        )
    elif firmware == "11.0.2.8":
        files = source(acs=67, saved_versions=[(4128, 67), (4129, 65)])
        assigned, _ = effective_source(files, {**identity(), "firmware-revision": firmware})
        peer.files = {**files, 3: assigned.source}


@pytest.mark.parametrize("firmware", ["10.0.0.2125", "10.0.2.11", "11.0.2.8", "12.0.2.11"])
@pytest.mark.parametrize("edit", [allocation(), movement()])
async def test_owned_udp_transfer_saved_identity_and_independent_io_publication(
    io_link, edit, firmware
):
    peer, native, target, service = io_link
    install_active_firmware(peer, firmware)
    _, plan = await review(io_link, edit)
    result = await service.apply(confirm(plan))
    assert result["result"]["status"] == "verified", result["result"]
    assert not result["pending"]
    assert len([e for e in peer.events if e == ("state", "start-restore")]) == 1
    with pytest.raises(ValueError, match="consumed"):
        await service.apply(confirm(plan))


@pytest.mark.parametrize("fault", ["silent-absence", "property-error"])
async def test_non_object_error_does_not_prove_absence(io_link, fault):
    peer, _, _, _ = io_link
    peer.io_fault = fault
    with pytest.raises(ValueError, match="presence/absence"):
        await review(io_link)
    assert not any(e[0] == "write" or e == ("state", "start-restore") for e in peer.events)


@pytest.mark.parametrize("firmware", ["10.0.0.2125", "10.0.2.11", "11.0.2.8", "12.0.2.11"])
async def test_saved_setting_change_rejects_stale_review_before_restore(io_link, firmware):
    install_active_firmware(io_link[0], firmware)
    peer, _, _, service = io_link
    _, plan = await review(io_link)
    peer.files[12] = bytes([peer.files[12][0] ^ 1]) + peer.files[12][1:]
    result = await service.apply(confirm(plan))
    assert result["result"]["status"] == "not_sent"
    assert not any(e[0] == "write" or e == ("state", "start-restore") for e in peer.events)


@pytest.mark.parametrize("firmware", ["10.0.0.2125", "10.0.2.11", "11.0.2.8", "12.0.2.11"])
async def test_wrong_publication_retains_uncertainty_readback_never_replays(io_link, firmware):
    install_active_firmware(io_link[0], firmware)
    peer, native, target, service = io_link
    _, plan = await review(io_link)
    peer.io_fault = "wrong-publication"
    result = await service.apply(confirm(plan))
    assert result["result"]["status"] == "unknown" and result["pending"], result
    count = len([e for e in peer.events if e[0] == "write"])
    peer.io_fault = ""
    checked = await service.readback(
        IOReadback(**target, operation_id="readback-runtime-io", receipt_id=result["intent"]["id"])
    )
    assert not checked["pending"] and checked["latest_readback"]["status"] == "verified"
    assert len([e for e in peer.events if e[0] == "write"]) == count


async def test_insufficient_file_capacity_cannot_start_restore(io_link):
    peer, _, _, service = io_link
    _, plan = await review(io_link)
    peer.application_capacity = 100
    result = await service.apply(confirm(plan))
    assert result["result"]["status"] == "not_sent"
    assert not any(e[0] == "write" or e == ("state", "start-restore") for e in peer.events)


def test_runtime_io_http_source_is_local_and_apply_requires_strict_confirmations(tmp_path):
    from bms_tool.app import create_app
    from fastapi.testclient import TestClient

    app = create_app(tmp_path)
    native = app.state.native_applications
    target = {"address": "127.0.0.1:47999", "router": None, "dnet": None}
    capture = native.storage.save(
        {
            "target": target,
            "device": "device,5136",
            "identity": identity(),
            "connector_config": {},
            "source_identity_matches": False,
        },
        source(),
    )
    body = {
        **target,
        "device": "device,5136",
        "operation_id": "authored-io-source",
        "capture_id": capture["id"],
        "snapshot_sha256": capture["evidence_sha256"],
        "edit": allocation(),
    }
    base = "/api/bacnet/controller/native-application/runtime-io"
    with TestClient(app) as client:
        headers = {"X-Studio-Token": client.get("/api/session").json()["token"]}
        assert client.post(base + "/source", json=body).status_code == 403
        response = client.post(base + "/source", json=body, headers=headers)
        assert response.status_code == 200, response.text
        assert (
            response.json()["controller_queries"] is response.json()["controller_writes"] is False
        )
        assert "token" not in response.json()
        r = client.post(
            base + "/apply",
            headers=headers,
            json={
                "token": "a" * 32,
                "review_sha256": "a" * 64,
                "local_io_testing_confirmed": "true",
                "application_transfer_confirmed": True,
            },
        )
        assert r.status_code == 422
        assert not native.storage.receipts()
        assert client.get("/api/session").json()["field_network_open"] is False


def with_sa_mapping(files, *, local_kind=2, duplicate=False):
    from bacpypes3.primitivedata import ClosingTag, OpeningTag, TagList
    from bms_tool.native_inputs import archive

    app = MoiIdentity(files[3])
    mapped = ObjectIdentifier((local_kind, 777))
    owner = native_record(
        527, 777, [(32527, encoded(CharacterString("8-1/network-value"))), (75, encoded(mapped))]
    )
    group = [
        OpeningTag(3),
        *mapped.encode(),
        OpeningTag(4),
        *ObjectIdentifier((0, 0)).encode(),
        ClosingTag(4),
        ClosingTag(3),
    ]
    packed = bytes(TagList(group + (group if duplicate else [])).encode().pduData)
    device = native_record(
        910,
        999,
        [
            (32527, encoded(CharacterString("8-1/307_2.910_999"))),
            (75, encoded(ObjectIdentifier((910, 999)))),
            (2858, encoded(Unsigned(202))),
            (1248, packed),
        ],
    )
    records = [app.data[r["offset"] : r["end_offset"]] for r in app.records] + [owner, device]
    return {**files, 3: archive(app, records)}


def test_network_sensor_maps_preserve_remote_ai_references_without_claiming_physical_io():
    files = with_sa_mapping(source())
    out, proof = compile_io(files, identity(), allocation())
    assert len(MoiIdentity(out).records) == 7
    assert proof["network_only_sa_devices"][0]["mapped_network_values"] == ["analog-value,777"]


def saved_sensor_files(*, value=1, storage=1, pid=518, local_kind=2):
    files = with_sa_mapping(
        source(acs=67, saved_versions=[(4128, 67), (4129, 65)]), local_kind=local_kind
    )
    files[11] += struct.pack(
        ">HIHBBHHH", 16, 910 << 22 | 999, pid, 0x6F, storage, 910, len(files[12]), 0
    )
    files[12] += bytes([value, header_crc(bytes([value])) ^ 255])
    return files


@pytest.mark.parametrize("value", [0, 1])
@pytest.mark.parametrize("edit", [allocation(), movement()])
def test_format_67_sensor_boolean_survives_local_io_review(value, edit):
    files = saved_sensor_files(value=value)
    original = dict(files)
    output, proof = compile_io(files, {**identity(), "firmware-revision": "11.0.2.8"}, edit)
    sensor = MoiIdentity(output).reader.records["8-1/307_2.910_999"]
    assert sensor["properties"][518]["scalar"] == {"datatype": "Boolean", "value": bool(value)}
    assert proof["network_only_sa_devices"][0]["mapped_network_values"] == ["analog-value,777"]
    assert proof["parameter_type_qualification"]["qualified_fields"] == 1
    assert files == original and not proof["controller_queries"] and not proof["controller_writes"]


@pytest.mark.parametrize(
    "options, error",
    [
        ({"storage": 16}, "qualified application datatype"),
        ({"pid": 519}, "Unqualified omitted"),
        ({"value": 2}, "Boolean"),
        ({"local_kind": 0}, "SA map"),
    ],
)
def test_format_67_saved_sensor_checks_remain_specific(options, error):
    with pytest.raises(ValueError, match=error):
        compile_io(
            saved_sensor_files(**options),
            {**identity(), "firmware-revision": "11.0.2.8"},
            allocation(),
        )


@pytest.mark.parametrize("pid", [4128, 4129])
def test_saved_format_change_cannot_qualify_sensor_boolean(pid):
    from bms_tool.native_parameter_qualification import qualify_parameter_additions

    files = saved_sensor_files()
    output, proof = compile_io(files, {**identity(), "firmware-revision": "11.0.2.8"}, allocation())
    merge = proof["saved_parameter_merge"]
    merge["changed_parameters"].append({"class": 194, "instance": 5136, "property": pid})
    with pytest.raises(ValueError, match="saved format change"):
        qualify_parameter_additions(output, merge)


@pytest.mark.parametrize("options", [{"local_kind": 0}, {"local_kind": 3}, {"duplicate": True}])
def test_sa_physical_or_ambiguous_maps_have_no_local_io_authority(options):
    with pytest.raises(ValueError, match="SA map"):
        compile_io(with_sa_mapping(source(), **options), identity(), allocation())


def test_runtime_configuration_guard_ignores_only_documented_typed_outputs():
    from bacpypes3.primitivedata import Real
    from bms_tool.native_inputs import archive, replace_properties
    from bms_tool.native_runtime_io import configuration_guard

    app, _ = effective_source(source(), identity())
    flow = native_record(
        570,
        599,
        [
            (32527, encoded(CharacterString("8-1/570_599"))),
            (75, encoded(ObjectIdentifier((570, 599)))),
            (3506, encoded(Real(0.1))),
            (65000, encoded(Real(2.5))),
        ],
    )
    original = MoiIdentity(
        archive(app, [app.data[r["offset"] : r["end_offset"]] for r in app.records] + [flow])
    )
    record = original.records[-1]

    def changed(pid, value):
        raw = replace_properties(original, record, {pid: bytes(value.encode().encode().pduData)})
        return MoiIdentity(
            archive(
                original,
                [original.data[r["offset"] : r["end_offset"]] for r in original.records[:-1]]
                + [raw],
            )
        )

    assert configuration_guard(original) == configuration_guard(changed(3506, Real(0.2)))
    assert configuration_guard(original) != configuration_guard(changed(65000, Real(3.5)))
    with pytest.raises(ValueError, match="finite Real"):
        configuration_guard(changed(3506, Unsigned(3)))


@pytest.mark.parametrize("change", ["selector", "custom-label", "firmware", "factory-source"])
async def test_unqualified_or_factory_bank_cannot_gain_live_review(io_link, change):
    peer, _, _, _ = io_link
    if change == "selector":
        peer.selector_value = 15
    elif change == "custom-label":
        peer.selector_label = "Different application"
    elif change == "firmware":
        peer.metadata["firmware-revision"] = "unqualified"
    else:
        peer.files = source()
    with pytest.raises(ValueError, match="custom|firmware|offline"):
        await review(io_link)
    assert not any(e[0] == "write" or e == ("state", "start-restore") for e in peer.events)


@pytest.mark.parametrize("firmware", ["10.0.0.2125", "10.0.2.11", "11.0.2.8"])
async def test_bank_change_after_review_cannot_start_restore(io_link, firmware):
    peer, _, _, service = io_link
    install_active_firmware(peer, firmware)
    _, plan = await review(io_link)
    peer.selector_value = 15
    result = await service.apply(confirm(plan))
    assert result["result"]["status"] == "not_sent"
    assert not any(e[0] == "write" or e == ("state", "start-restore") for e in peer.events)


@pytest.mark.parametrize("change", ["expired", "interface", "credentials", "digest"])
async def test_invalidated_io_reviews_cannot_start_restore(io_link, change):
    peer, native, _, service = io_link
    _, plan = await review(io_link)
    if change == "expired":
        service.plans[plan["token"]]["expires"] = 0
    elif change == "interface":
        native.bacnet.config["router"] = "127.0.0.2"
    elif change == "credentials":
        native.credentials.set(backup="different", restore="different")
    else:
        plan["review_sha256"] = "0" * 64
    if change in ("expired", "digest"):
        with pytest.raises(ValueError, match="expired|changed|consumed"):
            await service.apply(confirm(plan))
    else:
        result = await service.apply(confirm(plan))
        assert result["result"]["status"] == "not_sent"
    assert not any(e[0] == "write" or e == ("state", "start-restore") for e in peer.events)


def test_new_input_description_is_caller_supplied_and_not_equipment_specific():
    edit = {**allocation(), "name": "Pump-Proof", "description": "Independent current contact"}
    output, _ = compile_io(source(), identity(), edit)
    app = MoiIdentity(output)
    assert app.reader.scalar(app.records[-1], 28) == edit["description"]
    default, _ = compile_io(source(), identity(), allocation())
    app = MoiIdentity(default)
    assert app.reader.scalar(app.records[-1], 28) == ""


@pytest.mark.parametrize("firmware", ["10.0.0.2125", "10.0.2.11", "11.0.2.8", "12.0.2.11"])
async def test_reopen_persisted_application_then_restore_original(io_link, tmp_path, firmware):
    from .test_native_snapshot_restore import apply_request, saved_request

    peer, native, target, service = io_link
    install_active_firmware(peer, firmware)
    before = dict(peer.files)
    request, plan = await review(io_link, movement())
    original, _ = native.storage.load(request.capture_id)
    result = await service.apply(confirm(plan))
    assert result["result"]["status"] == "verified"
    assert peer.files[3] != before[3]
    # Model a reboot from persisted bytes. This exercises the tool against
    # an authored peer, not the boot loader or bank selector of physical hardware.
    for number, data in peer.files.items():
        (tmp_path / str(number)).write_bytes(data)
    peer.files = {i: (tmp_path / str(i)).read_bytes() for i in (3, 11, 12)}
    assert peer.files[11] == before[11] and peer.files[12] == before[12]
    app, _ = effective_source(
        peer.files, {"device": target["device"], **peer.metadata}, retained_copy=True
    )
    assert app.instance == 5136
    assert app.reader.scalar(app.records[2], 990) == movement()["slot"]
    restore = await native.preview_snapshot_restore(
        **target, **saved_request(original), operation_id="review-after-reload"
    )
    restored = await native.apply_snapshot_restore(**apply_request(restore))
    assert restored["result"]["status"] == "verified"
    assert peer.files == before
    assert peer.events.count(("state", "end-restore")) == 2


@pytest.mark.parametrize(
    "firmware,model",
    [
        ("12.0.1.34", "M4-CVM03050-0"),
        ("10.0.2.11", "M4-CVM03050-0P"),
        ("10.0.2.12", "M4-CVM03050-0"),
    ],
)
async def test_unqualified_bank_fails_before_selector_read(io_link, firmware, model):
    peer, _, target, service = io_link
    before = list(peer.events)
    with pytest.raises(ValueError, match="separately qualified"):
        await service.bank_guard(
            None, target, {**peer.metadata, "firmware-revision": firmware, "model-name": model}
        )
    assert peer.events == before


async def test_firmware_eleven_cannot_use_earlier_acs_for_live_review(io_link):
    peer, *_ = io_link
    peer.metadata["firmware-revision"] = "11.0.2.8"
    with pytest.raises(ValueError, match="separately qualified CV firmware"):
        await review(io_link)
    assert not any(e[0] == "write" or e == ("state", "start-restore") for e in peer.events)


@pytest.mark.parametrize("fault", ["acs", "dmcs", "selector-appeared", "selector-property"])
async def test_cv12_modified_runtime_cannot_start_restore(io_link, fault):
    peer, _, _, service = io_link
    install_active_firmware(peer, "12.0.2.11")
    _, plan = await review(io_link)
    assert plan["application_bank"]["mode"] == "direct-application"
    if fault == "acs":
        peer.live_format = (67, 65)
    elif fault == "dmcs":
        peer.live_format = (68, 66)
    elif fault == "selector-appeared":
        peer.selector_absent = False
    else:
        peer.io_fault = fault
    result = await service.apply(confirm(plan))
    assert result["result"]["status"] == "not_sent"
    assert not any(e[0] == "write" or e == ("state", "start-restore") for e in peer.events)


@pytest.mark.parametrize(
    "case", ["factory", "reassigned", "format", "model", "missing", "unmatched"]
)
def test_cv12_requires_matching_captured_application(case):
    responding = {**identity(), "firmware-revision": "12.0.2.11"}
    if case == "model":
        responding["model-name"] = "M4-CVM03050-0P"
    acs = 67 if case == "format" else 68
    files = source(
        root_id={"factory": 1, "reassigned": 5137}.get(case, 5136),
        root_name=responding["object-name"],
        acs=acs,
        saved_versions=[] if case == "missing" else [(4128, acs), (4129, 65)],
    )
    with pytest.raises(ValueError, match="format|qualified|identity"):
        compile_io(files, responding, allocation(), matched_capture=case != "unmatched")


@pytest.mark.parametrize("fault", ["", "changed-application", "unproven-absence", "wrong-setting"])
async def test_pending_allocation_requires_exact_original_after_recovery(io_link, fault):
    peer, _, target, service = io_link
    install_active_firmware(peer, "12.0.2.11")
    before = dict(peer.files)
    _, plan = await review(io_link)
    peer.io_fault = "wrong-publication"
    receipt = await service.apply(confirm(plan))
    assert receipt["pending"] and receipt["result"]["status"] == "unknown"
    writes = peer.events.count(("state", "start-restore"))
    peer.files = dict(before)
    peer.io_fault = "property-error" if fault == "unproven-absence" else ""
    if fault == "changed-application":
        peer.files[3] = before[3] + b"x"
    if fault == "wrong-setting":
        peer.files[11] = before[11].replace(b"Authored controller", b"Different equipment")
        assert peer.files[11] != before[11]
    query = IOReadback(
        **target, operation_id="read-original-allocation", receipt_id=receipt["intent"]["id"]
    )
    if fault:
        with pytest.raises(ValueError):
            await service.readback(query)
        assert service.native.storage.receipt(query.receipt_id)["pending"]
    else:
        result = await service.readback(query)
        assert not result["pending"]
        assert result["result"]["status"] == "unknown"
        assert result["latest_readback"]["status"] == "recovered_original"
        assert not result["latest_readback"]["proposed_change_verified"]
    assert peer.events.count(("state", "start-restore")) == writes


@pytest.mark.parametrize("acs", [66, 68])
def test_runtime_allocation_preserves_native_layout_and_sequence(acs):
    from bms_tool.native_inputs import archive

    files = source(
        root_id=5136,
        root_name="Authored controller",
        acs=acs,
        saved_versions=[(4128, acs), (4129, 65)],
    )
    original = MoiIdentity(files[3])
    control = native_record(575, 1, [(75, encoded(ObjectIdentifier((575, 1))))])
    layout = native_record(127, 1, [(3383, encoded(Unsigned(2))), (3384, encoded(Unsigned(4)))])
    files[3] = archive(
        original,
        [
            *[original.data[r["offset"] : r["end_offset"]] for r in original.records[:-1]],
            control,
            layout,
        ],
    )
    device = {**identity(), "firmware-revision": "12.0.2.11" if acs == 68 else "10.0.2.11"}
    output, _ = compile_io(files, device, allocation(), matched_capture=True)
    checked = MoiIdentity(output)
    last = checked.records[-1]
    assert checked.data[last["offset"] : last["end_offset"]] == layout
    assert [r["class_id"] for r in checked.records[-3:]] == (
        [242, 575, 127] if acs == 68 else [575, 242, 127]
    )


def direct_sensor(peer):
    install_active_firmware(peer, "12.0.2.11")
    files = with_sa_mapping(peer.files)
    files[11] += struct.pack(">HIHBBHHH", 16, 910 << 22 | 999, 518, 0x6F, 1, 910, len(files[12]), 0)
    files[12] += bytes([1, header_crc(bytes([1])) ^ 255])
    peer.files = files


async def test_direct_saved_only_sensor_and_exact_original_restore(io_link):
    from .test_native_snapshot_restore import apply_request, saved_request

    peer, native, target, service = io_link
    direct_sensor(peer)
    original = dict(peer.files)
    request, plan = await review(io_link)
    before, _ = native.storage.load(request.capture_id)
    assert plan["compilation"]["saved_only_fields"] == [
        {"class": 910, "instance": 999, "property": 518}
    ]
    result = await service.apply(confirm(plan))
    assert result["result"]["status"] == "verified", result["result"]
    sensor = MoiIdentity(peer.files[3]).reader.records["8-1/307_2.910_999"]
    assert 518 not in sensor["properties"]
    restore = await native.preview_snapshot_restore(
        **target, **saved_request(before), operation_id="direct-restore"
    )
    assert restore["compilation"]["original_direct_image"] is True
    assert restore["payload_sha256"] == sha(original[3])
    assert restore["restore_source"]["compilation"]["compiled_sha256"] != sha(original[3])
    receipt = await native.apply_snapshot_restore(**apply_request(restore))
    assert receipt["result"]["status"] == "verified", receipt["result"]
    assert not receipt["pending"] and peer.files == original


@pytest.mark.parametrize("fault", ["missing", "false"])
async def test_direct_saved_only_field_must_return_from_controller(io_link, fault):
    from bms_tool.native_snapshot_restore import merged, require_saved_fields

    peer = io_link[0]
    direct_sensor(peer)
    expected = merged(peer.files)[1]
    after = dict(peer.files)
    if fault == "missing":
        after[11] = after[11][:-16]
        after[12] = after[12][:-2]
    else:
        after[12] = after[12][:-2] + bytes([0, header_crc(bytes([0])) ^ 255])
    with pytest.raises(ValueError, match="saved field|missing"):
        require_saved_fields(after, expected, [{"class": 910, "instance": 999, "property": 518}])


async def test_direct_analog_modes_are_local_copies_only(io_link):
    from bms_tool.native_inputs import NativeInputCompiler, compile_input

    from .test_native_inputs import allocation as analog
    from .test_native_inputs import config

    peer = io_link[0]
    direct_sensor(peer)
    files = dict(peer.files)
    actual = {**peer.metadata, "device": f"device,{peer.instance}"}
    with pytest.raises(ValueError, match="qualified local input"):
        compile_input(files, analog(3))
    with pytest.raises(ValueError, match="exact direct"):
        NativeInputCompiler(files, local_identity={**actual, "firmware-revision": "12.0.0.0"})
    compiler = NativeInputCompiler(files, local_identity=actual)
    assert "current" not in compiler.source()["hardware"]["modes"]
    payload, _ = compiler.compile(analog(3))
    for mode, setup in (("resistance", 0), ("voltage", 1)):
        compiler = NativeInputCompiler({**files, 3: payload}, local_identity=actual)
        (row,) = [r for r in compiler.source()["inputs"] if r["slot"] == 3]
        payload, report = compiler.compile(
            dict(
                action="mode",
                object_instance=3000010,
                slot=3,
                configuration_sha256=row["configuration_sha256"],
                configuration=config(mode),
            )
        )
        assert report["stored_configuration"]["setup"] == setup
        assert 518 not in MoiIdentity(payload).reader.records["8-1/307_2.910_999"]["properties"]
    assert peer.files == files and not peer.events


async def test_direct_allocation_rejects_numeric_overlap_with_another_type(io_link):
    peer = io_link[0]
    install_active_firmware(peer, "12.0.2.11")
    with pytest.raises(ValueError, match="unused numeric instance"):
        await review(io_link, {**allocation(), "object_instance": 1019})
    assert not any(event[0] == "write" for event in peer.events)


def add_saved_hardware_period(files, instance, value, *, initial=-1.0, pid=3545):
    from bacpypes3.primitivedata import Real
    from bms_tool.native_inputs import archive

    app = MoiIdentity(files[3])
    module = native_record(
        252,
        instance,
        [
            (32527, encoded(CharacterString(f"8-1/252_{instance}"))),
            (75, encoded(ObjectIdentifier((252, instance)))),
            (pid, encoded(Real(initial))),
        ],
    )
    files[3] = archive(
        app, [*[app.data[r["offset"] : r["end_offset"]] for r in app.records], module]
    )
    files[11] += struct.pack(
        ">HIHBBHHH", 16, 252 << 22 | instance, pid, 0x6F, 4, 252, len(files[12]), 0
    )
    payload = struct.pack(">f", value)
    files[12] += payload + bytes([header_crc(payload) ^ 255])


async def test_direct_saved_period_exact_rollback(io_link):
    from .test_native_snapshot_restore import apply_request, saved_request

    peer, native, target, service = io_link
    direct_sensor(peer)
    add_saved_hardware_period(peer.files, 480, 15.0)
    add_saved_hardware_period(peer.files, 481, 45.0)
    original = dict(peer.files)
    request, plan = await review(io_link)
    before, _ = native.storage.load(request.capture_id)
    result = await service.apply(confirm(plan))
    assert result["result"]["status"] == "verified"
    restore = await native.preview_snapshot_restore(
        **target, **saved_request(before), operation_id="period-restore"
    )
    assert restore["compilation"]["original_direct_image"] is True
    assert restore["payload_sha256"] == sha(original[3])
    receipt = await native.apply_snapshot_restore(**apply_request(restore))
    assert receipt["result"]["status"] == "verified", receipt["result"]
    assert not receipt["pending"] and peer.files == original


@pytest.mark.parametrize("problem", ["missing", "different"])
async def test_direct_saved_period_must_survive_without_materialized_value(io_link, problem):
    from bms_tool.native_snapshot_restore import direct_restore_fields, merged, require_saved_fields

    from .test_native_default_transfer import real_slot
    from .test_native_snapshot_restore import saved_request

    peer, native, target, service = io_link
    direct_sensor(peer)
    add_saved_hardware_period(peer.files, 480, 15.0)
    original = dict(peer.files)
    request, plan = await review(io_link)
    before, _ = native.storage.load(request.capture_id)
    receipt = await service.apply(confirm(plan))
    assert receipt["result"]["status"] == "verified"
    expected = merged(original)[1]
    fields = direct_restore_fields(original, expected)
    assert {"class": 252, "instance": 480, "property": 3545} in fields
    after = dict(original)
    for files in (peer.files, after):
        if problem == "missing":
            files[11] = files[11][:-16]
            files[12] = files[12][:-5]
        else:
            real_slot(files, -5, struct.pack(">f", 30.0))
    # The edited app still embeds the period, so checking the effective value alone is unsafe.
    with pytest.raises(ValueError, match="saved hardware period|saved field"):
        await native.preview_snapshot_restore(
            **target, **saved_request(before), operation_id="lost-period"
        )
    with pytest.raises(ValueError, match="saved hardware period|saved field"):
        require_saved_fields(after, expected, fields)
    assert peer.events.count(("state", "start-restore")) == 1


@pytest.mark.parametrize(
    ("pid", "initial", "period"),
    [(3545, 10.0, 15.0), (3545, -1.0, 0.0), (3545, -1.0, -5.0), (3414, -1.0, 15.0)],
)
async def test_direct_saved_period_exception_is_specific(io_link, pid, initial, period):
    from bms_tool.native_snapshot_restore import direct_restore_fields, merged

    peer = io_link[0]
    direct_sensor(peer)
    add_saved_hardware_period(peer.files, 480, period, initial=initial, pid=pid)
    with pytest.raises(ValueError, match="requires the original native image"):
        direct_restore_fields(peer.files, merged(peer.files)[1])


@pytest.mark.parametrize("timing", ["before-apply", "after-restore"])
async def test_direct_saved_period_lost_after_review(io_link, timing):
    from .test_native_snapshot_restore import apply_request, saved_request

    peer, native, target, service = io_link
    direct_sensor(peer)
    add_saved_hardware_period(peer.files, 480, 15.0)
    request, plan = await review(io_link)
    before, _ = native.storage.load(request.capture_id)
    assert (await service.apply(confirm(plan)))["result"]["status"] == "verified"
    restore = await native.preview_snapshot_restore(
        **target, **saved_request(before), operation_id="review-period"
    )

    def drop_period():
        peer.files[11] = peer.files[11][:-16]
        peer.files[12] = peer.files[12][:-5]

    if timing == "before-apply":
        drop_period()
    else:
        original = peer.do_ReinitializeDeviceRequest

        async def state(self, request):
            if str(request.reinitializedStateOfDevice) == "end-restore":
                drop_period()
            await original(request)

        peer.do_ReinitializeDeviceRequest = types.MethodType(state, peer)

    receipt = await native.apply_snapshot_restore(**apply_request(restore))
    writes = peer.events.count(("state", "start-restore"))
    if timing == "before-apply":
        assert receipt["result"]["status"] == "not_sent", receipt["result"]
        assert receipt["intent"] is None and writes == 1
    else:
        assert receipt["result"]["status"] == "unknown" and receipt["pending"], receipt["result"]
        assert "saved hardware period" in receipt["result"]["error"]
        assert writes == 2
