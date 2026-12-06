"""Authored diagrams with literal native identifiers and independent expected results."""

import pytest
from bms_tool.app import create_app
from bms_tool.caf import NS, CafArchive
from bms_tool.caf_activity_evaluation import Activity
from fastapi.testclient import TestClient

from .test_caf_graph import pack, prop, record, shorts

DRAWING = "example/536_1"


def good(v):
    return {"value": v, "reliable": True}


def enum(pid, domain, code):
    return prop(pid, f'<enum set="{domain}">{code}</enum>')


def node(cid, typ, instance, ref, extra):
    return (
        f'<object classid="{cid}" classVersion="1.0" objectid="{instance}" ref="{ref}">'
        + prop(75, f'<BACoid id="{typ}">{instance}</BACoid>')
        + prop(32527, f"<string>{ref}</string>")
        + extra
        + "</object>"
    )


def authored(
    cid=561,
    code=43,
    setup=(288, 13),
    pins=((7000, False), (7001, False)),
    binary=False,
    *,
    duplicate_wire=False,
    comparator_difference=0.0,
):
    ids = []
    children = []
    sources = []
    for i, (pin, boolean) in enumerate(pins):
        if pin == 637:
            continue
        typ, cls, fn = (5, 530, 232) if boolean else (2, 526, 230)
        inst = 11 + i
        ref = f"{DRAWING}.{typ}_{inst}"
        ids.append((typ, inst))
        sources.append((ref, pin))
        children.append(
            node(
                cls,
                typ,
                inst,
                ref,
                enum(3670, 433, fn)
                + enum(3365, 509, 7000 + i)
                + prop(2390, f"<string>Input {pin}</string>"),
            )
        )
    ix = len(ids)
    opref = DRAWING + f".{cid}_25"
    ids.append((cid, 25))
    children.append(
        node(
            cid,
            cid,
            25,
            opref,
            enum(3670, 432, code)
            + (enum(518, *setup) if setup else "")
            + prop(2390, "<string>Arithmetical operation</string>"),
        )
    )
    for i, (pin, boolean) in enumerate((*pins, (85, binary))):
        cls = (531 if pin == 85 else 530) if boolean else (527 if pin == 85 else 526)
        typ = 5 if boolean else 2
        value = (
            "<boolean>0</boolean>"
            if boolean
            else f"<float>{comparator_difference if pin == 637 else 0.0}</float>"
        )
        children.append(
            node(
                cls,
                typ,
                40 + i,
                opref + f".{typ}_{40 + i}",
                enum(3365, 509, pin) + prop(3113, value),
            )
        )
    typ, cls, fn = (5, 531, 235) if binary else (2, 527, 233)
    out = DRAWING + f".{typ}_26"
    ids.append((typ, 26))
    children.append(
        node(
            cls,
            typ,
            26,
            out,
            enum(3670, 433, fn)
            + enum(3365, 509, 8000)
            + prop(2390, "<string>Calculated value</string>"),
        )
    )
    wires = [(i, 663, ix, p) for i, (_, p) in enumerate(sources)] + [(ix, 85, ix + 1, 513)]
    if duplicate_wire:
        wires.append(wires[0])

    def arr(vals):
        return "<array>" + "".join(vals) + "</array>"

    def ls(vals):
        return "<listof>" + "".join(vals) + "</listof>"

    data = enum(3670, 432, 0) + prop(2390, "<string>Example activity</string>")
    data += prop(
        3184,
        arr(
            f'<enum set="509">{p}</enum>'
            for p in [*(7000 + i for i, (pin, _) in enumerate(pins) if pin != 637), 8000]
        ),
    )
    data += prop(3375, arr(f'<BACoid id="{t}">{i}</BACoid>' for t, i in ids)) + prop(
        3117, arr(shorts(*range(len(ids))))
    )
    data += prop(3118, arr(record(*shorts(*wire)) for wire in wires))
    data += prop(
        3383,
        ls(
            record(f"<float>{i * 5}</float>", "<float>1</float>", *shorts(0))
            for i in range(len(ids))
        ),
    )
    data += prop(3384, ls(record("<boolean>0</boolean>", "<string></string>") for _ in wires))
    device = node(
        194,
        8,
        2,
        "example",
        prop(4128, "<unsignedByte>62</unsignedByte>")
        + prop(4129, "<unsignedByte>62</unsignedByte>"),
    )
    return (
        pack(
            (
                f'<objects xmlns="{NS}">'
                + device
                + node(536, 536, 1, DRAWING, data)
                + "".join(children)
                + "</objects>"
            ).encode()
        ),
        sources,
        out,
        opref,
    )


@pytest.mark.parametrize(
    "cid,code,setup,pins,output,values,expected",
    [
        (561, 41, (288, 14), [(7000, 0), (7001, 0)], False, [4, 3], 7),
        (561, 43, (288, 13), [(7000, 0), (7001, 0)], False, [4, 3], 1),
        (561, 40, (288, 15), [(7000, 0), (7001, 0)], False, [4, 3], 12),
        (561, 42, (288, 12), [(7000, 0), (7001, 0)], False, [12, 3], 4),
        (561, 58, (288, 17), [(7000, 0), (7001, 0)], False, [-1, 3], 3),
        (561, 59, (288, 18), [(7000, 0), (7001, 0)], False, [-1, 3], -1),
        (560, 28, (287, 1), [(50083, 0), (50084, 0), (637, 0)], True, [3, 3], False),
        (560, 32, (287, 3), [(50083, 0), (50084, 0), (637, 0)], True, [3, 3], True),
        (559, 24, (286, 1), [(7000, 1), (7001, 1)], True, [True, False], False),
        (559, 25, (286, 2), [(7000, 1), (7001, 1)], True, [True, False], True),
        (559, 26, (286, 3), [(7000, 1), (7001, 1)], True, [True, True], False),
        (562, 14, None, [(961, 1), (7000, 0), (7001, 0)], False, [True, 4, 9], 9),
    ],
)
def test_real_diagram_operations_and_typed_boundaries(
    cid, code, setup, pins, output, values, expected
):
    data, ports, out, _ = authored(cid, code, setup, pins, output)
    model = Activity(CafArchive(data), DRAWING)
    result = model.evaluate({k: good(v) for (k, _), v in zip(ports, values, strict=True)}, {})
    assert result["outputs"][out] == good(expected)
    assert (
        result["next_memory"] == {}
        and not result["field_writes"]
        and not result["native_runtime_executed"]
    )


@pytest.mark.parametrize("fn,binary", [(79, False), (81, True)])
def test_last_value_requires_explicit_prior_state_and_captures_next_state(fn, binary):
    data, pins, out, block = authored(538, fn, None, [(513, binary)], binary)
    model = Activity(CafArchive(data), DRAWING)
    val = {"value": True if binary else 8, "reliable": False}
    initial = good(False if binary else 3)
    with pytest.raises(ValueError, match="exactly"):
        model.evaluate({pins[0][0]: val}, {})
    result = model.evaluate({pins[0][0]: val}, {block: initial})
    assert result["outputs"][out] == initial and result["next_memory"][block] == val
    assert model.evaluate({pins[0][0]: val}, result["next_memory"])["outputs"][out] == val


@pytest.mark.parametrize("fn,binary", [(21, False), (23, True)])
def test_reliability_check(fn, binary):
    data, pins, out, _ = authored(539, fn, None, [(513, binary)], True)
    model = Activity(CafArchive(data), DRAWING)
    assert model.evaluate({pins[0][0]: {"value": True if binary else 4, "reliable": False}}, {})[
        "outputs"
    ][out] == good(False)


def test_fail_closed_on_unqualified_programs_and_inputs():
    for opts in [dict(duplicate_wire=True), dict(code=400), dict(setup=(288, 99))]:
        with pytest.raises(ValueError):
            Activity(CafArchive(authored(**opts)[0]), DRAWING)
    data, pins, _, _ = authored(
        560,
        32,
        (287, 3),
        [(50083, False), (50084, False), (637, False)],
        True,
        comparator_difference=2,
    )
    with pytest.raises(ValueError, match="hysteresis"):
        Activity(CafArchive(data), DRAWING).evaluate({k: good(4) for k, _ in pins}, {})
    m = Activity(CafArchive(authored()[0]), DRAWING)
    for v in [True, 1e300, float("nan"), "4"]:
        with pytest.raises(ValueError):
            m.evaluate({k: good(v) for k in m.inputs}, {})
    data, pins, _, _ = authored(561, 42, (288, 12))
    with pytest.raises(ValueError, match="zero"):
        Activity(CafArchive(data), DRAWING).evaluate({k: good(0) for k, _ in pins}, {})


def test_actual_http_uses_open_document_identity_and_session(tmp_path):
    data, ports, out, _ = authored()
    client = TestClient(create_app(tmp_path))
    headers = {"X-Studio-Token": client.get("/api/session").json()["token"]}
    sha = client.post("/api/caf", headers=headers, files={"file": data}).json()["sha256"]
    path = f"/api/caf/{sha}/activity-pass"
    assert client.get(path, params={"diagram": DRAWING}).json()["blocks"] == 4
    body = dict(
        source_sha256=sha,
        diagram=DRAWING,
        inputs={ports[0][0]: good(10), ports[1][0]: good(3)},
        memory={},
    )
    assert client.post(path, json=body).status_code == 403
    assert (
        client.post(path, json={**body, "source_sha256": "0" * 64}, headers=headers).status_code
        == 422
    )
    assert client.post(path, json=body, headers=headers).json()["outputs"][out] == good(7)
