"""Exercise the reviewed engineering round trip through the CLI, API and exact native bytes."""

import gzip
import json
import sys
from xml.etree import ElementTree as ET

import pytest
from bacpypes3.primitivedata import Boolean, CharacterString, ObjectIdentifier, Real, Unsigned
from bms_tool.__main__ import main
from bms_tool.app import create_app
from bms_tool.caf import CafArchive
from bms_tool.caf_graph import CafGraph
from bms_tool.moi_identity import MoiIdentity, sha
from bms_tool.native_caf_compile import compile_copy
from bms_tool.native_caf_export import export_caf
from bms_tool.native_caf_workflow import convert
from fastapi.testclient import TestClient

from .test_controller_application import encoded, native_record
from .test_moi_parameters import parameters_source
from .test_native_caf_export import BLOCK, GRAPH, RELEASE, catalog, fixture, frame


def args(source=None, classes=None):
    return dict(application=source or fixture(), release=RELEASE, catalog=classes or catalog())


def edited_doc(inputs):
    base = CafArchive(convert(**inputs)[0])
    return base.patch([dict(ref=BLOCK, property=3113, old="30.5", value="24.25")])[0]


@pytest.mark.parametrize("compressed", [False, True])
def test_noop_exact_and_reopen_local_scalar_and_root_footer_changes(compressed):
    s = fixture()
    inputs = args(gzip.compress(s, mtime=1) if compressed else s)
    c = CafArchive(convert(**inputs)[0])
    same, proof = compile_copy(**inputs, edited=c.original)
    assert same == inputs["application"] and proof["changes"] == []
    edited = c._copy_xml(
        c.xml.replace(b"<float>-2.25</float>", b"<float>-5</float>").replace(
            b"<float>30.5</float>", b"<float>24</float>"
        )
    )
    raw, review = compile_copy(**inputs, edited=edited)
    orig, rebuilt = MoiIdentity(s), MoiIdentity(raw)
    assert orig.data[:14] == rebuilt.data[:14]
    differences = [
        i for i, (a, b) in enumerate(zip(orig.data, rebuilt.data, strict=True)) if a != b
    ]
    assert len(differences) <= 8
    assert orig.records[0]["sha256"] == rebuilt.records[0]["sha256"]
    assert orig.records[1]["sha256"] == rebuilt.records[1]["sha256"]
    assert [row["values"][0]["field"] for row in review["changes"]] == ["member 0 x", "default"]
    after = CafArchive(export_caf(raw, RELEASE, inputs["catalog"])[0])
    assert CafGraph(after).diagram(GRAPH)["blocks"][0]["layout"]["x"] == "-5.0"
    assert review["field_writes"] is False and not review["firmware_startup_verified"]


def richer():
    types = ET.fromstring(catalog())
    graph = types.find("./objectClass[@id='575']/propertyDefns")
    members = graph.find("./property[@id='3384']/uniqueProp/listofProp/uniqueProp/structProp")
    members.clear()
    for t in ("boolean", "string"):
        ET.SubElement(members, "structElementProp", type=t)
    for cid, typ in ((527, "float"), (530, "boolean")):
        cls = ET.SubElement(types, "objectClass", id=str(cid), superClassid="8", classVersion="1.0")
        ET.SubElement(ET.SubElement(cls, "propertyDefns"), "property", id="3113", type=typ)
    orig = MoiIdentity(fixture())
    root = orig.data[orig.root["offset"] : orig.root["end_offset"]]
    ids = [17, 19, 21, 23, 25]
    oids = [(2, n) if i < 4 else (5, n) for i, n in enumerate(ids)]

    def nums(row):
        return b"".join(encoded(Unsigned(n)) for n in row)

    def grouped(rows):
        return b"".join(b"\x3e" + row + b"\x3f" for row in rows)

    seq = native_record(
        575,
        1,
        [
            (32527, encoded(CharacterString(GRAPH))),
            (3375, b"".join(encoded(ObjectIdentifier(k)) for k in oids)),
            (3117, nums(range(5))),
            (3118, grouped([nums((0, 663, 2, 513)), nums((1, 663, 3, 513))])),
        ],
    )
    nodes = []
    for i, (obj, n) in enumerate(oids):
        cid = 526 if i < 2 else 527 if i < 4 else 530
        nodes.append(
            native_record(
                cid,
                n,
                [
                    (32527, encoded(CharacterString(f"{GRAPH}.{obj}_{n}"))),
                    (75, encoded(ObjectIdentifier((obj, n)))),
                    (2390, encoded(CharacterString("Block " + str(i)))),
                    (3113, encoded(Boolean(False) if i == 4 else Real(10 + i))),
                ],
            )
        )
    footer = native_record(
        127,
        1,
        [
            (
                3383,
                grouped([encoded(Real(i)) + encoded(Real(2)) + encoded(Unsigned(1)) for i in ids]),
            ),
            (3384, grouped([encoded(Boolean(False)) + encoded(CharacterString(""))] * 2)),
        ],
    )
    return args(frame(root, seq, *nodes, footer), ET.tostring(types))


def test_guarded_rewire_order_and_boolean_default():
    inputs = richer()
    a = CafArchive(convert(**inputs)[0])
    change = dict(diagram_ref=GRAPH, wire_index=0, old=[0, 663, 2, 513], source_ref=GRAPH + ".2_19")
    wiring, _ = CafGraph(a).rewire_sources([change])
    edited = CafArchive(wiring)
    xml = edited.xml.replace(
        b"<unsignedShort>0</unsignedShort><unsignedShort>1</unsignedShort>",
        b"<unsignedShort>1</unsignedShort><unsignedShort>0</unsignedShort>",
        1,
    )
    xml = xml.replace(
        b'<property id="3113"><data><boolean>0', b'<property id="3113"><data><boolean>1', 1
    )
    out, rep = compile_copy(**inputs, edited=edited._copy_xml(xml))
    assert {x["property"] for x in rep["changes"]} == {3117, 3118, 3113}
    actual = MoiIdentity(out)
    restored = actual.reader.diagram(GRAPH)
    assert restored["execution_order"] == [1, 0, 2, 3, 4]
    assert restored["connections"][0]["source_ref"] == change["source_ref"]
    assert actual.reader.scalar(actual.reader.records[GRAPH + ".5_25"], 3113) is True
    assert sha(out) == rep["output_sha256"]


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        (b"<float>30.5</float>", b'<float unit="other">20</float>', "differs"),
        (b"<float>30.5</float>", b"<float>1e999</float>", "finite|range"),
        (b'objectid="17"', b'objectid="19"', "identity"),
        (b"<string>Heating limit</string>", b"<string>Renamed controller</string>", "Unsupported"),
        (
            b"</objects>",
            b'<object classid="526" ref="extra" objectid="42"/></objects>',
            "membership",
        ),
        (b"</objects>", b"<unknown/></objects>", "structure"),
        (b"<unsignedShort>5</unsignedShort>", b"<unsignedShort>9</unsignedShort>", "style"),
        (
            b"<string>Heating limit</string>",
            b"<string>Heating limit</string><float>8</float>",
            "Unsupported",
        ),
    ],
)
def test_unknown_or_partial_changes_never_yield_a_copy(old, new, message):
    c = CafArchive(convert(**args())[0])
    with pytest.raises(ValueError, match=message):
        compile_copy(**args(), edited=c._copy_xml(c.xml.replace(old, new, 1)))


def test_reject_unsafe_rewire_and_order():
    inputs = richer()
    c = CafArchive(convert(**inputs)[0])
    prefix = b'<property id="3118"><data><array><struct><structElement><unsignedShort>'
    bad = c.xml.replace(prefix + b"0", prefix + b"2", 1)
    with pytest.raises(ValueError, match="configuration|source port"):
        compile_copy(**inputs, edited=c._copy_xml(bad))
    prefix = b'<property id="3117"><data><array><unsignedShort>'
    bad = c.xml.replace(prefix + b"0", prefix + b"2", 1).replace(
        b">2</unsignedShort><unsignedShort>3", b">0</unsignedShort><unsignedShort>3", 1
    )
    with pytest.raises(ValueError, match="relationship"):
        compile_copy(**inputs, edited=c._copy_xml(bad))


def test_saved_pair_source_and_stale_file_review(tmp_path, monkeypatch, capsys):
    original, static, dynamic = parameters_source(modules=0, compressed=False)
    app = MoiIdentity(original)
    a = frame(app.data[app.root["offset"] : app.root["end_offset"]])
    pair = dict(**args(a), static=static, dynamic=dynamic)
    caf, _ = convert(**pair)
    output, report = compile_copy(**pair, edited=caf)
    assert sha(output) == report["effective_source_sha256"] and output != a
    assert MoiIdentity(output).reader.scalar(MoiIdentity(output).root, 900) == 3.5
    inputs = args()
    files = {**inputs, "edited": edited_doc(inputs)}
    url = "/api/caf/native-files/compile"
    client = TestClient(create_app(tmp_path / "server"))
    assert client.post(url, files=files).status_code == 403
    headers = {"X-Studio-Token": client.get("/api/session").json()["token"]}
    review = client.post(url, files=files, headers=headers).json()
    received = client.post(
        url, files=files, data={"review_sha256": review["review_sha256"]}, headers=headers
    )
    assert (
        sha(received.content)
        == review["output_sha256"]
        == received.headers["X-Native-Output-SHA256"]
    )
    for changed in [
        dict(**inputs, edited=convert(**inputs)[0]),
        {**files, "release": RELEASE + b" "},
    ]:
        r = client.post(
            url, files=changed, data={"review_sha256": review["review_sha256"]}, headers=headers
        )
        assert r.status_code == 422 and "changed" in r.json()["detail"]
    flags = []
    for key, data in files.items():
        path = tmp_path / key
        path.write_bytes(data)
        flags.extend(["--" + key, str(path)])
    command = ["bms-tool", "caf-to-native", *flags]
    monkeypatch.setattr(sys, "argv", command)
    main()
    assert json.loads(capsys.readouterr().out)["review_sha256"] == review["review_sha256"]
    dest = tmp_path / "new.moi"
    monkeypatch.setattr(sys, "argv", command + ["--review-sha256", "f" * 64, "--output", str(dest)])
    with pytest.raises(SystemExit):
        main()
    assert not dest.exists()
    monkeypatch.setattr(
        sys, "argv", command + ["--review-sha256", review["review_sha256"], "--output", str(dest)]
    )
    main()
    assert dest.read_bytes() == received.content
