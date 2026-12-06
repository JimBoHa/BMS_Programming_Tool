"""Authored release definitions and length-framed records for engineering-file conversion."""

import gzip
import json
import struct
import sys
from xml.etree import ElementTree as ET

import pytest
from bacpypes3.primitivedata import CharacterString, ObjectIdentifier, Real, Unsigned
from bms_tool.__main__ import main
from bms_tool.app import create_app
from bms_tool.caf import CafArchive, Q
from bms_tool.native_caf_export import export_caf
from bms_tool.native_caf_workflow import convert
from fastapi.testclient import TestClient

from .test_controller_application import encoded, native_record
from .test_moi_parameters import parameters_source

RELEASE = b"<ReleaseMode><DatabaseVersion>10.2.0.1</DatabaseVersion><AcsVersion>62</AcsVersion><DmcsVersion>62</DmcsVersion></ReleaseMode>"
ROOT, GRAPH, BLOCK = "controller", "controller/575_1", "controller/575_1.2_17"


def catalog():
    classes = ET.Element("objectClasses")

    def cls(cid, base=None):
        attrs = {"id": str(cid), "classVersion": "1.0"}
        if base is not None:
            attrs["superClassid"] = str(base)
        return ET.SubElement(ET.SubElement(classes, "objectClass", attrs), "propertyDefns")

    def field(parent, pid, kind):
        return ET.SubElement(parent, "property", id=str(pid), type=kind)

    base = cls(8)
    for pid, typ in [(75, "BACoid"), (32527, "string"), (2390, "string")]:
        field(base, pid, typ)
    device = cls(470, 8)
    for pid, typ in [
        (4128, "unsignedShort"),
        (4129, "unsignedShort"),
        (70, "string"),
        (900, "float"),
        (901, "unsignedLong"),
        (902, "short"),
        (903, "boolean"),
        (904, "string"),
    ]:
        field(device, pid, typ)
    graph = cls(575, 8)
    for pid, kind, typ in [
        (3375, "array", "BACoid"),
        (3117, "array", "unsignedShort"),
        (3118, "array", "struct"),
        (3383, "listof", "struct"),
        (3384, "listof", "struct"),
    ]:
        f = ET.SubElement(
            ET.SubElement(field(graph, pid, kind), "uniqueProp"), kind + "Prop", type=typ
        )
        if typ == "struct":
            fields = ET.SubElement(ET.SubElement(f, "uniqueProp"), "structProp")
            for t in ["float", "float", "unsignedShort"] if pid == 3383 else ["unsignedShort"] * 4:
                ET.SubElement(fields, "structElementProp", type=t)
    block = cls(526, 8)
    field(block, 3113, "float")
    return ET.tostring(classes)


def frame(*rows):
    return struct.pack("<6sHHI", b"\x02\x00MOI\0", 470, 1, len(rows)) + b"".join(
        struct.pack("<H", len(r) + 2) + r for r in rows
    )


def fixture(*, footer_oid=1, version=62, extra=()):
    rows = [
        native_record(
            470,
            31,
            [
                (32527, encoded(CharacterString(ROOT))),
                (75, encoded(ObjectIdentifier((8, 31)))),
                (2390, encoded(CharacterString("Training controller"))),
                (4128, encoded(Unsigned(version))),
                (4129, encoded(Unsigned(62))),
            ],
        ),
        native_record(
            575,
            1,
            [
                (32527, encoded(CharacterString(GRAPH))),
                (3375, encoded(ObjectIdentifier((2, 17)))),
                (3117, encoded(Unsigned(0))),
                (3118, b""),
            ],
        ),
        native_record(
            526,
            17,
            [
                (32527, encoded(CharacterString(BLOCK))),
                (75, encoded(ObjectIdentifier((2, 17)))),
                (2390, encoded(CharacterString("Heating limit"))),
                (3113, encoded(Real(30.5))),
                *extra,
            ],
        ),
        native_record(
            127,
            footer_oid,
            [
                (
                    3383,
                    b"\x3e"
                    + encoded(Real(-2.25))
                    + encoded(Real(10))
                    + encoded(Unsigned(5))
                    + b"\x3f",
                ),
                (3384, b""),
            ],
        ),
    ]
    return frame(*rows)


def test_deterministic_reopened_graph_and_edit():
    from bms_tool.caf_graph import CafGraph

    source = fixture()
    data, report = export_caf(source, RELEASE, catalog())
    zipped, other = export_caf(gzip.compress(source, mtime=0), RELEASE, catalog())
    assert data == zipped and report["source_sha256"] != other["source_sha256"]
    assert report["objects"] == 3 and report["properties"] == 15
    original = CafArchive(data)
    graph = CafGraph(original).diagram(GRAPH)
    assert [(r["ref"], r["layout"]) for r in graph["blocks"]] == [
        (BLOCK, {"x": "-2.25", "y": "10.0", "opaque_code": 5})
    ]
    changed, _ = original.patch(
        [{"ref": BLOCK, "property": "3113", "old": "30.5", "value": "28.25"}]
    )
    assert CafArchive(changed).objects[BLOCK].find(f"{Q}property[@id='3113']")[0][0].text == "28.25"
    assert original.objects[BLOCK].find(f"{Q}property[@id='3113']")[0][0].text == "30.5"


@pytest.mark.parametrize(
    ("source", "release", "classes", "error"),
    [
        (fixture(footer_oid=3), RELEASE, catalog(), "footer"),
        (fixture(version=63), RELEASE, catalog(), "62/62"),
        (fixture(extra=[(65505, encoded(Unsigned(1)))]), RELEASE, catalog(), "declaration"),
        (fixture(), RELEASE.replace(b"10.2", b"11.0"), catalog(), "10.2"),
        (fixture(), RELEASE, b'<!DOCTYPE x [<!ENTITY y "bad">]><objectClasses/>', "Invalid"),
        (fixture(), RELEASE, catalog().replace(b'type="float"', b'type="double"'), "property"),
        (fixture()[:-1], RELEASE, catalog(), "record"),
    ],
)
def test_refuse_partial_or_wrong_package(source, release, classes, error):
    with pytest.raises(ValueError, match=error):
        convert(source, release, classes)


def test_paired_saved_values():
    from bms_tool.moi_identity import MoiIdentity

    original, static, dynamic = parameters_source(modules=0, compressed=False)
    indexed = MoiIdentity(original)
    original = frame(indexed.data[indexed.root["offset"] : indexed.root["end_offset"]])
    with pytest.raises(ValueError, match="together"):
        convert(original, RELEASE, catalog(), static)
    data, proof = convert(original, RELEASE, catalog(), static, dynamic)
    c = CafArchive(data)
    assert c.objects[ROOT].find(f"{Q}property[@id='900']")[0][0].text == "3.5"
    assert proof["saved_parameters_included"] and set(proof["input_sha256"]) == {
        "application",
        "release",
        "catalog",
        "static",
        "dynamic",
    }
    with pytest.raises(ValueError):
        convert(original, RELEASE, catalog(), static, dynamic[:-1])


def test_api_and_cli_share_verified_inputs_and_preserve_existing_files(
    tmp_path, monkeypatch, capsys
):
    inputs = {"application": fixture(), "release": RELEASE, "catalog": catalog()}
    client = TestClient(create_app(tmp_path / "server"))
    url = "/api/caf/native-files/export"
    assert client.post(url, files=inputs).status_code == 403
    headers = {"X-Studio-Token": client.get("/api/session").json()["token"]}
    response = client.post(url, files=inputs, headers=headers)
    assert response.status_code == 200, response.text[:120]
    files = []
    for key, value in inputs.items():
        path = tmp_path / key
        path.write_bytes(value)
        files += ["--" + key, str(path)]
    result = tmp_path / "copy.caf"
    monkeypatch.setattr(sys, "argv", ["bms-tool", "native-to-caf", *files, "--output", str(result)])
    main()
    report = json.loads(capsys.readouterr().out)
    assert (
        result.read_bytes() == response.content
        and report["caf_sha256"] == response.headers["X-CAF-SHA256"]
    )
    for key, digest in report["input_sha256"].items():
        assert response.headers["X-Input-" + key + "-SHA256"] == digest
    with pytest.raises(SystemExit):
        main()
    assert result.read_bytes() == response.content
    assert (
        client.post(url, files={**inputs, "static": b"unpaired"}, headers=headers).status_code
        == 422
    )


def test_reference_paths_numeric_variants_and_character_encodings():
    from bacpypes3.pdu import PDUData
    from bacpypes3.primitivedata import Enumerated, Tag
    from bms_tool.native_caf_schema import Shape
    from bms_tool.native_caf_values import decode_value

    def decode(wire, definition):
        pdu = PDUData(wire)
        tags = []
        while pdu.pduData:
            tags.append(Tag.decode(pdu))
        return decode_value(tags, definition)

    assert decode(b"\x73\x04\x03\xa9", Shape("string")).text == "Ω"
    assert decode(b"\x72\x05\xe9", Shape("string")).text == "é"
    ref = encoded(CharacterString("local")) + b"\x3e\x3f" + encoded(Enumerated(85))
    result = decode(ref, Shape("attrref"))
    assert result.text == "local" and result.attrib == {"id": "85"}
    inner = Shape("struct", (Shape("numeric"), Shape("enum", enum_set="40")))
    values = decode(
        b"\x3e" + encoded(Real(1.5)) + encoded(Enumerated(2)) + b"\x3f", Shape("array", (inner,))
    )
    assert values[0][0][0].tag == "float" and values[0][1][0].attrib == {"set": "40"}
    for invalid in [
        encoded(CharacterString("bad")) + b"\x3e\x21\x01\x3f" + encoded(Enumerated(85)),
        ref + b"\x21\x01",
    ]:
        with pytest.raises(ValueError):
            decode(invalid, Shape("attrref"))
    for invalid in [b"\x72\x03\x41", b"\x72\x00\x02"]:
        with pytest.raises(ValueError):
            decode(invalid, Shape("string"))
