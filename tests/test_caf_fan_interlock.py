"""Wholly authored CV port and connection examples. No vendor projects."""

import hashlib
from xml.etree.ElementTree import tostring

import pytest
from bms_tool.app import create_app
from bms_tool.caf import CafArchive
from bms_tool.caf_fan_interlock import prepare
from bms_tool.caf_graph import CafGraph
from fastapi.testclient import TestClient

from tests.test_caf_cv_terminals import cv_xml, edit
from tests.test_caf_graph import prop, record, shorts
from tests.test_caf_hardware import fixture

MAIN = "8-1/575_1"


def example(order=range(5)):
    blocks = [
        (592, 656, 85, 529, None),
        (556, 790, 8000, 529, "3_20"),
        (536, 6653, 8001, 527, None),
        (555, 693, 7000, 528, "4_40"),
        (555, 689, 7000, 526, "1_50"),
    ]

    def obj(ref, cls, oid, num, fields):
        return (
            f'<object classid="{cls}" classVersion="1.0" ref="{ref}" objectid="{num}">'
            + prop(75, f'<BACoid id="{oid}">{num}</BACoid>')
            + prop(32527, f"<string>{ref}</string>")
            + fields
            + "</object>"
        )

    members = ""
    children = ""
    for i, (cls, standard, port, pin, point) in enumerate(blocks, 10):
        members += f'<BACoid id="{cls}">{i}</BACoid>'
        block = f"{MAIN}.{cls}_{i}"
        fields = prop(3670, f'<enum set="432">{standard}</enum>')
        if point:
            fields += prop(
                3399 if cls == 556 else 3672,
                f'<array><attrref id="85">8-1/{point}</attrref></array>',
            )
        children += obj(block, cls, cls, i, fields)
        fields = prop(3365, f'<enum set="509">{port}</enum>')
        oid = 2
        if pin in (528, 529):
            oid = 19
            fields += prop(74, "<unsignedShort>2</unsignedShort>") + prop(
                931, '<enum set="802">647</enum>'
            )
            if point:
                fields += prop(3113, '<enum set="647">0</enum>')
        else:
            fields += prop(117, '<enum set="507">98</enum>')
            if point:
                fields += prop(3113, "<float>0</float>")
        children += obj(f"{block}.{oid}_{i + 10}", pin, oid, i + 10, fields)
    wires = [(0, 85, 3, 7000), (2, 8001, 4, 7000)]
    fields = (
        prop(3671, "<string>10.7.1.13</string>")
        + prop(3375, f"<array>{members}</array>")
        + prop(3117, "<array>" + "".join(shorts(*order)) + "</array>")
        + prop(3118, "<array>" + "".join(record(*shorts(*w)) for w in wires) + "</array>")
        + prop(
            3383,
            "<listof>"
            + record("<float>1</float>", "<float>2</float>", *shorts(0)) * 5
            + "</listof>",
        )
        + prop(
            3384,
            "<listof>" + record("<boolean>false</boolean>", "<string></string>") * 2 + "</listof>",
        )
    )
    data = cv_xml(obj(MAIN, 575, 575, 1, fields) + children).decode()
    binary = prop(931, '<enum set="801">83</enum>')
    return (
        data.replace(
            '<jobInfo><opaque untouched="true">not a program compiler</opaque></jobInfo>',
            "<jobInfo/>",
        )
        .replace(prop(931, "<unsignedByte>0</unsignedByte>"), binary)
        .replace(prop(2390, "<string>Relay</string>"), binary + prop(518, "<enum>0</enum>"))
        .replace(
            prop(2390, "<string>Valve</string>"),
            prop(117, '<enum set="507">98</enum>') + prop(661, '<enum set="0">5</enum>'),
        )
    ).encode()


def test_existing_fan_and_heat_program_accepts_interlock_after_rebinding():
    source = fixture(example())
    moved = CafArchive(edit(source, "8-1/1_50", 4, 5)[0])
    result, plan = prepare(moved.original)
    assert plan["heating_output"]["slot"] == 5
    assert plan["fan_request"]["slot"] == 1 and plan["fan_status"]["slot"] == 2
    assert not plan["field_transfer"] and not plan["physical_verification"]
    app = CafArchive(result)
    graph = CafGraph(app).diagram(MAIN)
    assert graph["execution_order"] == [0, 1, 2, 3, 5, 6, 7, 8, 4]
    assert [w["raw"] for w in graph["connections"]] == [
        [0, 85, 3, 7000],
        [8, 85, 4, 7000],
        [0, 85, 5, 50083],
        [1, 8000, 6, 50083],
        [5, 85, 7, 961],
        [2, 8001, 7, 7001],
        [6, 85, 8, 961],
        [7, 85, 8, 7001],
    ]
    assert len(app.objects) - len(moved.objects) == 20
    for ref in moved.objects.keys() - {MAIN}:
        # The UI's editable-enum metadata includes the archive digest. Compare the
        # objects themselves, including unknown and simulation properties.
        assert tostring(moved.objects[ref]) == tostring(app.objects[ref])
    assert app.xml.count(b'<enum set="647">1</enum>') == 2
    assert app.xml.count(prop(3113, "<float>0</float>").encode()) == 3
    with pytest.raises(ValueError, match="already installed"):
        prepare(result)


@pytest.mark.parametrize(
    "old,new",
    [
        (b'<enum set="647">0', b'<enum set="647">1'),
        (b'objectid="21"', b'objectid="22"'),
        (b"<float>0</float>", b"<float>100</float>"),
        (b"10.7.1.13", b"10.7.1.14"),
        (b">790</enum>", b">791</enum>"),
        (b">647</enum>", b">643</enum>"),
        (b">6653</enum>", b">6652</enum>"),
        (b">8-1/3_20</attrref>", b">8-1/0_10</attrref>"),
        (b">98</enum>", b">99</enum>"),
        (b">83</enum>", b">81</enum>"),
        (b">8001</unsignedShort>", b">8002</unsignedShort>"),
        (
            b">0</unsignedShort><unsignedShort>1</unsignedShort>",
            b">3</unsignedShort><unsignedShort>1</unsignedShort>",
        ),
    ],
)
def test_interlock_refuses_unknown_versions_types_commands_and_ports(old, new):
    assert old in example()
    with pytest.raises(ValueError):
        prepare(fixture(example().replace(old, new, 1)).original)


def test_export_rebuilds_the_reviewed_copy_and_requires_a_session(tmp_path):
    caf = fixture(example())
    with TestClient(create_app(tmp_path)) as client:
        headers = {"X-Studio-Token": client.get("/api/session").json()["token"]}
        base = f"/api/caf/{caf.hash}/hardware/fan-proof"
        req = {"source_sha256": caf.hash}
        assert (
            client.post(
                "/api/caf", files={"file": ("sample.caf", caf.original)}, headers=headers
            ).json()["sha256"]
            == caf.hash
        )
        assert client.post(base + "/preview", json=req).status_code == 403

        def post(action, **extra):
            return client.post(base + "/" + action, json=req | extra, headers=headers)

        assert post("preview", source_sha256="0" * 64).status_code == 422
        assert post("preview", controller="unknown").status_code == 422
        preview = post("preview")
        assert preview.status_code == 200, preview.text
        plan = preview.json()
        assert post("export").status_code == 422
        assert post("export", review_sha256="f" * 64).status_code == 422
        assert (
            client.post(
                base + "/export", json=req | {"review_sha256": plan["review_sha256"]}
            ).status_code
            == 403
        )
        result = post("export", review_sha256=plan["review_sha256"])
        assert result.status_code == 200
        assert (
            hashlib.sha256(result.content).hexdigest()
            == plan["result_sha256"]
            == result.headers["X-CAF-Output-SHA256"]
        )
        assert result.content == prepare(caf.original)[0]


def test_duplicate_writer_rejected_even_outside_the_main_diagram():
    other = (
        '<object classid="555" classVersion="1.0" ref="8-1/555_88" objectid="88">'
        + prop(3672, '<array><attrref id="85">8-1/1_50</attrref></array>')
        + "</object>"
    )
    data = example().replace(b"<jobInfo/>", other.encode() + b"<jobInfo/>")
    with pytest.raises(ValueError, match="application writer"):
        prepare(fixture(data).original)


@pytest.mark.parametrize(
    "request_on,proof_on,expected", [(0, 0, 0), (0, 1, 0), (1, 0, 0), (1, 1, 42.5)]
)
def test_each_request_and_proof_combination_in_the_exported_graph(request_on, proof_on, expected):
    """Evaluate only the new comparator/selector subset from serialized ports."""
    from bms_tool.caf import Q

    out, _ = prepare(fixture(example()).original)
    archive = CafArchive(out)
    graph = CafGraph(archive).diagram(MAIN)
    ports = {(0, 85): request_on, (1, 8000): proof_on, (2, 8001): 42.5}

    def scalar(obj, pid):
        return archive.scalar(obj.find(f"{Q}property[@id='{pid}']"))["text"]

    for i in graph["execution_order"]:
        if i < 3:
            continue
        inputs = {
            pin: ports[src, output]
            for src, output, dst, pin in (w["raw"] for w in graph["connections"])
            if dst == i
        }
        if i == 3:
            assert inputs[7000] == request_on
            continue
        if i == 4:
            assert inputs[7000] == expected
            continue
        ref = graph["blocks"][i]["ref"]
        for k, child in archive.objects.items():
            if k.startswith(ref + ".") and child.find(f"{Q}property[@id='3113']") is not None:
                inputs[int(scalar(child, 3365))] = float(scalar(child, 3113))
        block = archive.objects[ref]
        if block.get("classid") == "560":
            assert scalar(block, 518) == "5"
            ports[i, 85] = inputs[50083] == inputs[50084]
        else:
            assert block.get("classid") == "562"
            ports[i, 85] = inputs[7001] if inputs[961] else inputs[7000]


def test_insert_proof_and_request_in_their_own_execution_passes():
    # Sensor, demand, request, relay and valve. The lower request index
    # starts a new scan through the unscheduled control blocks.
    order = [1, 2, 0, 3, 4]
    source = fixture(example(order))
    result, _ = prepare(source.original)
    graph = CafGraph(CafArchive(result)).diagram(MAIN)
    execution = graph["execution_order"]
    assert [v for v in execution if v < 5] == order
    assert execution == [1, 2, 6, 0, 5, 7, 8, 3, 4]
    for wire in graph["connections"]:
        driver, _, consumer, _ = wire["raw"]
        assert execution.index(driver) < execution.index(consumer)
