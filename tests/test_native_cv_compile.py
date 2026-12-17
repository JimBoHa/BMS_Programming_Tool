"""Authored CV application and loopback background-inspection tests."""

import json
import struct
import sys
from xml.etree import ElementTree as ET

import pytest
from bacpypes3.apdu import ReadPropertyACK
from bacpypes3.constructeddata import Any
from bacpypes3.pdu import PDUData
from bacpypes3.primitivedata import (
    Boolean,
    CharacterString,
    Enumerated,
    ObjectIdentifier,
    TagList,
    Unsigned,
)
from bms_tool.__main__ import main
from bms_tool.caf import CafArchive, Q
from bms_tool.moi_identity import MoiIdentity, seal
from bms_tool.native_applications import NativeCapture
from bms_tool.native_caf_export import export_caf
from bms_tool.native_caf_schema import Shape
from bms_tool.native_caf_values import decode_value
from bms_tool.native_cv_compile import compile_cv
from bms_tool.native_cv_stage import inspect_cv
from bms_tool.native_cv_values import encode_value

from .test_controller_application import encoded, native_record
from .test_native_applications import native_link as native_link
from .test_native_caf_compile import richer
from .test_native_caf_export import ROOT


def example(version=67, *, buses=False, roles=None):
    data = richer()
    db = "10.7.1.13" if version == 67 else "10.6.1.392"
    release = (
        f"<ReleaseMode><DatabaseVersion>{db}</DatabaseVersion><AcsVersion>{version}</AcsVersion>"
        "<DmcsVersion>65</DmcsVersion></ReleaseMode>"
    ).encode()
    types = data["catalog"].replace(b'id="470"', b'id="194"')
    app = MoiIdentity(data["application"])
    rows = [app.data[r["offset"] : r["end_offset"]] for r in app.records]
    rows[0] = native_record(
        194,
        31,
        [
            (32527, encoded(CharacterString(ROOT))),
            (75, encoded(ObjectIdentifier((8, 31)))),
            (70, encoded(CharacterString("M4-CVM03050-0"))),
            (2390, encoded(CharacterString("Sample unit"))),
            (4128, encoded(Unsigned(version))),
            (4129, encoded(Unsigned(65))),
        ],
    )
    rows[1] = rows[1][:-1] + b"\x09\x4b\x2e" + encoded(ObjectIdentifier((575, 1))) + b"\x2f\x1f"
    # A later addition can follow the drawing table.
    rows[-1], rows[-2] = rows[-2], rows[-1]
    if buses:
        rows[1] = (
            rows[1][:-1]
            + b"\x0a\x09\x56\x2e"
            + encoded(CharacterString("Sample unit"))
            + b"\x2f\x1f"
        )
        tree = ET.fromstring(types)
        for cid, num, station, network in [(415, 1, 6, 400), (307, 2, 0, 700)]:
            if roles is not None:
                cid = 307
            if tree.find(f"objectClass[@id='{cid}']") is None:
                node = ET.SubElement(
                    tree, "objectClass", id=str(cid), classVersion="1.0", superClassid="8"
                )
                fields = ET.SubElement(node, "propertyDefns")
                ET.SubElement(fields, "property", id="875", type="unsignedShort")
                ET.SubElement(fields, "property", id="2858", type="unsignedByte")
                ET.SubElement(fields, "property", id="1180", type="unsignedByte")
            role = (
                []
                if roles is None or roles[num - 1] is None
                else [(1180, encoded(Unsigned(roles[num - 1])))]
            )
            rows.append(
                native_record(
                    cid,
                    num,
                    [
                        (32527, encoded(CharacterString(f"{ROOT}/{cid}_{num}"))),
                        (75, encoded(ObjectIdentifier((cid, num)))),
                        (875, encoded(Unsigned(network))),
                        (2858, encoded(Unsigned(station))),
                        *role,
                    ],
                )
            )
        types = ET.tostring(tree)
    raw = struct.pack("<6sHHI", b"\x02\x00MOI\0", 194, 1, len(rows)) + b"".join(
        struct.pack("<H", len(row) + 2) + row for row in rows
    )
    caf, _ = export_caf(raw, release, types, cv=True)
    return raw, caf, release, types


@pytest.mark.parametrize("version", [66, 67])
def test_cv_graph_canonical_and_preserved_layout(version):
    raw, caf, release, types = example(version)
    image, proof = compile_cv(caf, release, types)
    assert proof["diagrams"] == 1 and proof["connections"] == 2 and proof["objects"] == 7
    assert not proof["field_writes"] and not proof["runtime_verified"]
    assert MoiIdentity(image).records[-1]["class_id"] == 127
    assert compile_cv(export_caf(image, release, types, cv=True)[0], release, types)[0] == image
    exact, _ = compile_cv(caf, release, types, reference=raw)
    assert MoiIdentity(exact).data == raw
    before = CafArchive(caf)
    edited = before._copy_xml(before.xml.replace(b"<float>10.0</float>", b"<float>2.5</float>"))
    result, _ = compile_cv(edited, release, types, reference=raw)
    readback = MoiIdentity(result)
    assert readback.reader.scalar(readback.records[2], 3113) == 2.5
    assert (
        sum(
            a["sha256"] != b["sha256"]
            for a, b in zip(MoiIdentity(raw).records, readback.records, strict=True)
        )
        == 1
    )
    with pytest.raises(ValueError, match="62/62"):
        export_caf(image, release, types)


@pytest.mark.parametrize(
    "kind,text,native",
    [
        ("date", "*.*.*.*", "a4ffffffff"),
        ("time", "5.6.7.*", "b4050607ff"),
        ("date", "2024.2.29.*", "a47c021dff"),
        ("bits", "101", "8205a0"),
        ("string", "A", "73040041"),
        ("boolean", "true", "11"),
        ("short", "-9", "31f7"),
        ("enum", "256", "920100"),
        ("hexBinary", "ABab", "62abab"),
        ("float", "2.5", "4440200000"),
    ],
)
def test_typed_encoding(kind, text, native):
    item = ET.Element(Q + kind)
    item.text = text
    raw = encode_value(item, Shape(kind))
    assert raw.hex() == native
    decoded = decode_value(list(TagList.decode(PDUData(raw))), Shape(kind), cv=True)
    decoded.tag = Q + decoded.tag
    assert encode_value(decoded, Shape(kind)) == raw


@pytest.mark.parametrize(
    "kind,text",
    [
        ("enum", "-1"),
        ("float", "nan"),
        ("float", "1e90"),
        ("boolean", "maybe"),
        ("time", "24.1.1.*"),
        ("bits", "20"),
        ("unsignedShort", "65536"),
        ("short", "-32769"),
    ],
)
def test_bad_atomic_value(kind, text):
    item = ET.Element(Q + kind)
    item.text = text
    with pytest.raises(ValueError):
        encode_value(item, Shape(kind))


def test_changed_or_incomplete_sources_refused():
    raw, caf, release, types = example()
    c = CafArchive(caf)
    for before, after in [
        (b'classVersion="1.0"', b'classVersion="2.0"'),
        (b"Sample unit", b"Sample unit</string><string>extra"),
        (b"<float>10.0</float>", b"<float>1.0</float></data><data><float>3.0</float>"),
        (b"M4-CVM03050-0", b"Other"),
        (b'objectid="17"', b'objectid="19"'),
        (b"</objects>", b"<unknown/></objects>"),
        (b"<unsignedShort>663</unsignedShort>", b"<unsignedShort>65536</unsignedShort>"),
    ]:
        assert before in c.xml
        with pytest.raises(ValueError):
            compile_cv(c._copy_xml(c.xml.replace(before, after, 1)), release, types)
    with pytest.raises(ValueError, match="release"):
        compile_cv(caf, release.replace(b"10.7.1.13", b"10.6.1.392"), types)
    with pytest.raises(ValueError, match="matching ACS"):
        compile_cv(caf, example(66)[2], types)
    with pytest.raises(ValueError, match="record"):
        compile_cv(caf, release, types, reference=raw[:-1])


def test_cli_bound_review_no_overwrite(monkeypatch, tmp_path, capsys):
    raw, caf, release, types = example()
    args = ["studio", "compile-cv"]
    for name, content in (
        ("caf", caf),
        ("catalog", types),
        ("release", release),
        ("reference", raw),
    ):
        path = tmp_path / name
        path.write_bytes(content)
        args.extend(["--" + name, str(path)])
    monkeypatch.setattr(sys, "argv", args)
    main()
    review = json.loads(capsys.readouterr().out)
    output = tmp_path / "candidate.moi"
    args.extend(["--output", str(output), "--review-sha256", "stale"])
    with pytest.raises(SystemExit):
        main()
    assert not output.exists()
    args[-1] = review["review_sha256"]
    main()
    assert MoiIdentity(output.read_bytes()).data == raw
    with pytest.raises(SystemExit):
        main()


@pytest.mark.parametrize("changed", [False, True])
async def test_background_inspection_read_only(native_link, monkeypatch, changed):
    peer, _, _, service, target = native_link
    peer.metadata["model-name"] = "M4-CVM03050-0"
    old = peer.do_ReadPropertyRequest
    seen = []

    async def reply(request):
        pid = int(request.propertyIdentifier)
        fid = int(request.objectIdentifier[1])
        values = {
            43: CharacterString(".moi"),
            99: Boolean(True),
            42: Unsigned(100 if fid == 3 else 0),
            3380: Unsigned(400 if fid == 3 else 800),
            4128: Unsigned(67),
            4129: Unsigned(65),
            50354: Enumerated(int(changed and 50354 in seen)),
            847: Enumerated(6),
        }
        if pid not in values:
            return await old(request)
        seen.append(pid)
        await peer.response(
            ReadPropertyACK(
                context=request,
                objectIdentifier=request.objectIdentifier,
                propertyIdentifier=request.propertyIdentifier,
                propertyValue=Any(values[pid]),
            )
        )

    monkeypatch.setattr(peer, "do_ReadPropertyRequest", reply)
    options = NativeCapture(**target, operation_id="inspect-background")
    if changed:
        with pytest.raises(ValueError, match="changed"):
            await inspect_cv(service, options)
    else:
        result = await inspect_cv(service, options)
        assert result["files"] == {
            "3": {"capacity": 400, "type": ".moi", "read_only": True, "size": 100},
            "13": {"capacity": 800, "type": ".moi", "read_only": True, "size": 0},
        }
        assert result["field_writes"] is False and result["activation_verified"] is False
    assert seen.count(50354) == 2 and not peer.events
    assert 13 not in service.files.writable_files


def inspection():
    content = {
        "profile": "cv-background-inspection/1",
        "identity": {
            "device": "device,42",
            "model-name": "M4-CVM03050-0",
            "object-name": "Training VAV",
            "vendor-identifier": 5,
            "firmware-revision": "training",
        },
        "target": {"router": "192.0.2.1", "dnet": 808, "address": "808:17"},
        "files": {
            "3": {"size": 100, "capacity": 101, "type": ".moi", "read_only": True},
            "13": {"size": 0, "capacity": 8192, "type": ".moi", "read_only": True},
        },
        "background_status": 0,
        "system_status": 0,
        "vendor_status": 6,
        "format_versions": {"acs": 67, "dmcs": 65},
        "field_writes": False,
    }
    return dict(content, inspection_sha256=seal(content))


def test_assign_template_and_reopen_all_routed_fields():
    _, caf, release, types = example(buses=True)
    info = inspection()
    image, report = compile_cv(caf, release, types, inspection=info)
    assert report["assignment"]["fits_reported_capacity"] == {"3": False, "13": True}
    assert report["instance"] == 42 and report["name"] == "Training VAV"
    before = MoiIdentity(compile_cv(caf, release, types)[0])
    after = MoiIdentity(image)
    assert [
        a["class_id"]
        for a, b in zip(before.records, after.records, strict=True)
        if a["sha256"] != b["sha256"]
    ] == [194, 575, 415]
    fc = next(r for r in after.records if r["class_id"] == 415)
    assert after.reader.scalar(fc, 875) == 808
    assert after.reader.scalar(fc, 2858) == 17
    assert before.reader.records.keys() == after.reader.records.keys()
    retained = dict(info)
    retained.pop("inspection_sha256")
    retained["files"] = dict(info["files"])
    retained["files"]["13"] = dict(retained["files"]["13"], size=52)
    retained["inspection_sha256"] = seal(retained)
    _, again = compile_cv(caf, release, types, inspection=retained)
    assert again["assignment"]["background_file"]["size"] == 52
    assert again["review_sha256"] != report["review_sha256"]
    info["target"]["address"] = "808:18"
    with pytest.raises(ValueError, match="changed"):
        compile_cv(caf, release, types, inspection=info)


@pytest.mark.parametrize(
    "problem", ["network", "busy", "format", "vendor", "bad_file_type", "direct", "wrong_model"]
)
def test_refuse_unsuitable_inspection(problem):
    _, caf, release, types = example(buses=True)
    info = inspection()
    info.pop("inspection_sha256")
    if problem == "network":
        info["target"]["dnet"] = 7
    elif problem == "busy":
        info["background_status"] = 1
    elif problem == "format":
        info["format_versions"]["acs"] = 66
    elif problem == "vendor":
        info["identity"]["vendor-identifier"] = 7
    elif problem == "bad_file_type":
        info["files"]["13"]["type"] = ".unknown"
    elif problem == "direct":
        info["target"]["router"] = None
    elif problem == "wrong_model":
        info["identity"]["model-name"] = "different"
    info["inspection_sha256"] = seal(info)
    with pytest.raises(ValueError):
        compile_cv(caf, release, types, inspection=info)


@pytest.mark.parametrize("problem", ["", "moved", "stale", "empty", "busy", "short", "different"])
async def test_preserve_existing_background_without_restore(native_link, monkeypatch, problem):
    from bacpypes3.apdu import AtomicReadFileACK
    from bacpypes3.basetypes import (
        AtomicReadFileACKAccessMethodChoice,
        AtomicReadFileACKAccessMethodStreamAccess,
    )
    from bms_tool.native_cv_stage import read_background

    peer, _, _, service, target = native_link
    peer.metadata["model-name"] = "M4-CVM03050-0"
    old = peer.do_ReadPropertyRequest
    raw = example()[0]
    size = 0 if problem == "empty" else len(raw)
    positions = []

    async def properties(request):
        pid = int(request.propertyIdentifier)
        fid = int(request.objectIdentifier[1])
        values = {
            43: CharacterString(".moi"),
            99: Boolean(True),
            42: Unsigned(123 if fid == 3 else size),
            3380: Unsigned(65536),
            4128: Unsigned(67),
            4129: Unsigned(65),
            50354: Enumerated(int(problem == "busy" or (problem == "moved" and bool(positions)))),
            847: Enumerated(6),
        }
        if pid not in values:
            return await old(request)
        await peer.response(
            ReadPropertyACK(
                context=request,
                objectIdentifier=request.objectIdentifier,
                propertyIdentifier=request.propertyIdentifier,
                propertyValue=Any(values[pid]),
            )
        )

    async def read(request):
        assert int(request.fileIdentifier[1]) == 13
        access = request.accessMethod.streamAccess
        start = int(access.fileStartPosition)
        positions.append(start)
        data = raw[:-1] if problem == "short" else raw
        if problem == "different" and positions.count(0) > 1:
            data = b"!" + data[1:]
        chunk = data[start : start + int(access.requestedOctetCount)]
        await peer.response(
            AtomicReadFileACK(
                context=request,
                endOfFile=start + len(chunk) == len(data),
                accessMethod=AtomicReadFileACKAccessMethodChoice(
                    streamAccess=AtomicReadFileACKAccessMethodStreamAccess(
                        fileStartPosition=start, fileData=chunk
                    )
                ),
            )
        )

    monkeypatch.setattr(peer, "do_ReadPropertyRequest", properties)
    monkeypatch.setattr(peer, "do_AtomicReadFileRequest", read)
    options = NativeCapture(**target, operation_id="inspect-existing")
    inspection = await inspect_cv(service, options)
    digest = "0" * 64 if problem == "stale" else inspection["inspection_sha256"]
    options = NativeCapture(**target, operation_id="preserve-existing")
    if problem:
        with pytest.raises(ValueError, match="background|inspection"):
            await read_background(service, options, digest)
    else:
        assert await read_background(service, options, digest) == raw
        assert positions.count(0) == 2
    if problem in {"empty", "busy", "stale"}:
        assert not positions
    if problem == "moved":
        assert positions.count(0) == 1
    assert not peer.events
    assert 13 not in service.files.writable_files


def test_background_copy_api_pins_selection_and_is_private(tmp_path, monkeypatch):
    from bms_tool.app import create_app
    from bms_tool.moi_identity import sha
    from fastapi.testclient import TestClient

    data = b"authored archive"
    calls = []

    async def copy(service, body, digest):
        calls.append((body.device, digest))
        return data

    monkeypatch.setattr("bms_tool.native_cv_stage.read_background", copy)
    url = "/api/bacnet/controller/native-application/cv/background-copy"
    body = {
        "operation_id": "save-background",
        "address": "127.0.0.1:47808",
        "device": "device,5136",
        "inspection_sha256": "c" * 64,
    }
    with TestClient(create_app(tmp_path)) as client:
        headers = {"X-Studio-Token": client.get("/api/session").json()["token"]}
        assert client.post(url, json=body).status_code == 403
        for bad in ({"inspection_sha256": ""}, {"file_id": 3}):
            assert client.post(url, json={**body, **bad}, headers=headers).status_code == 422
        assert not calls
        response = client.post(url, json=body, headers=headers)
        assert response.status_code == 200 and response.content == data
        assert calls == [(body["device"], body["inspection_sha256"])]
        assert "no-store" in response.headers["cache-control"]
        assert response.headers["x-bms-artifact-sha256"] == sha(data)
        assert response.headers["x-bms-inspection-sha256"] == body["inspection_sha256"]
        assert client.get("/api/session").json()["field_network_open"] is False


@pytest.mark.parametrize("size,code", [(3, "525"), (32, "508")])
def test_cct_upload_preserves_declared_bit_group_and_width(size, code):
    from bms_tool.native_caf_schema import shape

    definition = shape(
        ET.fromstring(
            f'<property type="bits"><uniqueProp><bitsProp set="{code}" size="{size}"/></uniqueProp></property>'
        )
    )
    bits = ET.Element(Q + "bits", set=code)
    bits.text = "1" + "0" * (size - 1)
    wire = encode_value(bits, definition)
    decoded = decode_value(list(TagList.decode(PDUData(wire))), definition, cv=True)
    assert decoded.attrib == {"set": code} and decoded.text == bits.text
    # Older exports omitted the display set.
    bits.attrib.clear()
    assert encode_value(bits, definition) == wire
    bits.set("set", "507")
    with pytest.raises(ValueError, match="set"):
        encode_value(bits, definition)
    bits.set("set", code)
    with pytest.raises(ValueError, match="set"):
        encode_value(bits, Shape("bits"))
    bits.text += "0"
    with pytest.raises(ValueError, match="width"):
        encode_value(bits, definition)
    short = ET.Element(Q + "bits")
    short.text = "00"
    tags = list(TagList.decode(PDUData(encode_value(short, Shape("bits")))))
    with pytest.raises(ValueError, match="width"):
        decode_value(tags, definition, cv=True)


def test_network_map_nested_bit_strings_obey_their_own_release_declaration():
    from bms_tool.native_caf_schema import shape

    field = shape(
        ET.fromstring(
            '<property type="array"><uniqueProp><arrayProp type="struct"><uniqueProp><structProp>'
            '<structElementProp type="bits"><uniqueProp><bitsProp size="32" set="508"/></uniqueProp>'
            "</structElementProp></structProp></uniqueProp></arrayProp></uniqueProp></property>"
        )
    )
    data = ET.fromstring(
        f'<array xmlns="{Q[1:-1]}"><struct><structElement><bits set="508">{"0" * 32}</bits></structElement></struct></array>'
    )
    raw = encode_value(data, field)
    data[0][0][0].attrib.clear()
    assert encode_value(data, field) == raw
    data[0][0][0].set("set", "525")
    with pytest.raises(ValueError, match="set"):
        encode_value(data, field)


@pytest.mark.parametrize("cid,pid,group,value", [(141, 104, "102", "0"), (524, 3111, "346", "1")])
def test_blank_cct_saved_enum_uses_only_the_qualified_declaration(cid, pid, group, value):
    from types import SimpleNamespace

    from bms_tool.native_cv_compile import _property

    obj = ET.fromstring(
        f'<object xmlns="{Q[1:-1]}"><property id="{pid}"><data><enum set="">{value}</enum></data></property></object>'
    )
    if cid == 141:
        prop = ET.SubElement(obj, Q + "property", id="74")
        ET.SubElement(ET.SubElement(prop, Q + "data"), Q + "unsignedShort").text = "4"
    schema = SimpleNamespace(property=lambda c, p: Shape("enum", enum_set=group))
    expected = encoded(Enumerated(int(value)))
    assert _property(obj, cid, pid, obj[0], schema) == expected
    with pytest.raises(ValueError, match="Enum set"):
        _property(obj, 1, pid, obj[0], schema)
    obj[0][0][0].text = "5"
    with pytest.raises(ValueError, match="out-of-range"):
        _property(obj, cid, pid, obj[0], schema)
    obj[0][0][0].text = value
    for bad in ("999", " ", "0"):
        obj[0][0][0].set("set", bad)
        with pytest.raises(ValueError, match="Enum set"):
            _property(obj, cid, pid, obj[0], schema)


def test_assign_factory_bus_pair_preserves_local_network_and_sa_bus():
    _, caf, release, types = example(buses=True, roles=(0, 1))
    image, report = compile_cv(caf, release, types, inspection=inspection())
    # Compare compiled images so both records use the same native string encoding.
    original = MoiIdentity(compile_cv(caf, release, types)[0])
    original_sa = next(r for r in original.records if original.reader.scalar(r, 75) == "307,2")
    result = MoiIdentity(image)
    fc, sa = [r for r in result.records if r["class_id"] == 307]
    assert result.reader.scalar(fc, 2858) == 17
    assert result.reader.scalar(fc, 875) == 400
    assert sa["sha256"] == original_sa["sha256"]
    assert report["assignment"]["station"]["network"] == 808
    assert report["assignment"]["image_fc_network"] == 400
    again, _ = export_caf(image, release, types, cv=True)
    assert compile_cv(again, release, types, inspection=inspection())[0] == image


@pytest.mark.parametrize("roles", [(0, 0), (1, 0), (0, 2), (None, 1), (0, None)])
def test_ambiguous_factory_bus_roles_are_rejected(roles):
    _, caf, release, types = example(buses=True, roles=roles)
    with pytest.raises(ValueError, match="bus role"):
        compile_cv(caf, release, types, inspection=inspection())


def test_blank_job_labels_are_not_executable_and_private_text_is_rejected():
    _, caf, release, types = example()
    src = CafArchive(caf)
    empty = b'<jobInfo xmlns="" contractNumber="" historyEntry="" jobName="" operator="" />'
    xml = src.xml.replace(b"</objects>", empty + b"</objects>")
    assert compile_cv(src._copy_xml(xml), release, types)[0] == compile_cv(caf, release, types)[0]
    for bad in (b'operator="x"', b'unrecognized=""'):
        with pytest.raises(ValueError):
            compile_cv(src._copy_xml(xml.replace(b'operator=""', bad)), release, types)


def test_inspected_station_can_fill_only_an_omitted_dedicated_fc_network():
    _, caf, release, types = example(buses=True)
    src = CafArchive(caf)
    field = b'<property id="875"><data><unsignedShort>400</unsignedShort></data></property>'
    assert field in src.xml
    sparse = src._copy_xml(src.xml.replace(field, b""))
    data, report = compile_cv(sparse, release, types, inspection=inspection())
    assert report["assignment"]["template"]["network"] is None
    assert report["assignment"]["image_fc_network"] == 808
    result = MoiIdentity(data)
    fc, sa = [r for r in result.records if r["class_id"] in (307, 415)]
    assert result.reader.scalar(fc, 875) == 808 and result.reader.scalar(sa, 875) == 700
    _, factory, _, _ = example(buses=True, roles=(0, 1))
    pair = CafArchive(factory)
    with pytest.raises(ValueError, match="875"):
        compile_cv(
            pair._copy_xml(pair.xml.replace(field, b"")), release, types, inspection=inspection()
        )
