"""Build a local CV parallel reheat CAF copy. No network or controller transfer."""

from __future__ import annotations

import html

from pydantic import Field

from .caf import CafArchive, Q
from .caf_constant_copy import MAX_ID, CafConstantCopies, _splice
from .caf_graph import CafGraph, _collection, _properties
from .caf_hardware import CV_MODEL, CafHardwareBindings
from .models import StrictModel
from .moi_identity import seal

PROFILE = "caf-cv-parallel-fan-interlock/1"


class FanProofReview(StrictModel):
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class FanProofExport(FanProofReview):
    review_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


def _one(items, purpose):
    rows = list(items)
    if len(rows) != 1:
        raise ValueError(f"Expected one {purpose}.")
    return rows[0]


def _value(record, pid, kind, value, **attrs):
    v = CafArchive.scalar(_properties(record).get(str(pid)))
    return v == {"type": kind, "text": str(value), "attributes": attrs}


def _points(archive, graph):
    inv = CafHardwareBindings(archive).summary()
    if not inv["supported"] or inv["model"] != CV_MODEL:
        raise ValueError("Requires a supported local CV hardware profile.")

    def find(cls, code, point_class, prop):
        block = _one(
            (
                b
                for b in graph["blocks"]
                if b["class_id"] == cls
                and b["class_version"] == "1.0"
                and _value(archive.objects[b["ref"]], 3670, "enum", code, set="432")
            ),
            f"standard block {code}",
        )
        refs = _collection(_properties(archive.objects[block["ref"]]), prop, "array")
        if (
            len(refs) != 1
            or refs[0].tag != Q + "attrref"
            or refs[0].attrib != {"id": "85"}
            or len(refs[0])
        ):
            raise ValueError("Expected a dedicated local present-value reference.")
        pt = _one(
            (
                p
                for p in inv["inputs"] + inv["outputs"]
                if p["ref"] == refs[0].text and p["class_id"] == point_class and p["movable"]
            ),
            "matching physical point",
        )
        hw = archive.objects[pt["ref"]]
        if point_class == "241":
            if not (_value(hw, 117, "enum", 98, set="507") and _value(hw, 661, "enum", 5, set="0")):
                raise ValueError("Requires the observed proportional percent output configuration.")
        elif not _value(hw, 931, "enum", 83, set="801"):
            raise ValueError("Unexpected binary hardware enumeration.")
        if point_class == "239" and not _value(hw, 518, "enum", 0):
            raise ValueError("Unexpected fan output setup.")
        if cls == "555":
            writers = [
                o
                for o in archive.objects.values()
                if any(
                    r.text == pt["ref"] and r.get("id") == "85"
                    for r in o.findall(f"{Q}property[@id='3672']//{Q}attrref")
                )
            ]
            _one(writers, "application writer for each output")
        return block["index"], pt

    return (
        find("556", 790, "242", "3399"),
        find("555", 693, "239", "3672"),
        find("555", 689, "241", "3672"),
    )


def _identity(obj, ref, typ):
    number = obj.get("objectid")
    if not (
        number
        and number.isascii()
        and number.isdecimal()
        and len(number) <= 7
        and str(int(number)) == number
        and int(number) <= MAX_ID
        and ref.rsplit(".", 1)[-1].rsplit("/", 1)[-1] == f"{typ}_{number}"
        and _value(obj, 75, "BACoid", number, id=typ)
        and _value(obj, 32527, "string", ref)
    ):
        raise ValueError("Inconsistent native object identity in the heat or fan path.")


def _pin(archive, block, port, cls):
    _identity(archive.objects[block["ref"]], block["ref"], block["class_id"])
    ref = block["ref"] + "."
    child = _one(
        (
            o
            for k, o in archive.objects.items()
            if k.startswith(ref)
            and "." not in k[len(ref) :]
            and _value(o, 3365, "enum", port, set="509")
        ),
        f"port {port}",
    )
    _identity(child, child.get("ref"), "19" if cls in {"528", "529"} else "2")
    if cls in {"527", "526"} and not _value(child, 117, "enum", 98, set="507"):
        raise ValueError("Requires a proportional heating signal in percent.")
    if (
        port in {8000, 7000}
        and cls in {"529", "528"}
        and not _value(child, 3113, "enum", 0, set="647")
    ):
        raise ValueError("Requires an Off default for the fan status and command ports.")
    if cls == "526" and not _value(child, 3113, "float", 0):
        raise ValueError("Requires a zero heating output default.")
    if child.get("classid") != cls or child.get("classVersion") != "1.0":
        raise ValueError("Unexpected port type.")
    if cls in {"529", "528"} and not (
        _value(child, 74, "unsignedShort", 2) and _value(child, 931, "enum", 647, set="802")
    ):
        raise ValueError("Requires the two-state fan enumeration.")


def _prop(pid, content):
    return f'<property id="{pid}"><data>{content}</data></property>'


def _enum(ns, value):
    return f'<enum set="{ns}">{value}</enum>'


def _obj(ref, cls, typ, num, fields):
    return (
        f'<object ref="{html.escape(ref)}" classid="{cls}" classVersion="1.0" objectid="{num}">'
        + _prop(32527, f"<string>{html.escape(ref)}</string>")
        + _prop(75, f'<BACoid id="{typ}">{num}</BACoid>')
        + "".join(_prop(i, fields[i]) for i in sorted(fields))
        + "</object>"
    )


def _struct(*items):
    return (
        "<struct>"
        + "".join(f"<structElement><{t}>{v}</{t}></structElement>" for t, v in items)
        + "</struct>"
    )


def _blocks(root, number):
    """Two explicit equality tests and two float selectors. Unproven selects zero."""
    objects = []
    members = []
    layout = []
    for i, label in enumerate(
        ("Fan requested", "Fan proven", "Fan request limit", "Fan proof limit")
    ):
        comparison = i < 2
        cls = 560 if comparison else 562
        ref = f"{root}.{cls}_{number}"
        if comparison:
            inputs = {74: "<unsignedShort>2</unsignedShort>", 931: _enum(802, 647)}
            fields = {518: _enum(287, 5), 3670: _enum(432, 34)}
            pins = [
                (531, 5, 85, {}),
                (526, 2, 637, {}),
                (528, 19, 50083, inputs),
                (528, 19, 50084, {**inputs, 3113: _enum(647, 1)}),
            ]
            exposed = (50083, 50084, 85)
        else:
            fields = {
                2381: "<listof><unsignedShort>0</unsignedShort><unsignedShort>2</unsignedShort></listof>",
                3122: "<unsignedShort>1</unsignedShort>",
                3670: _enum(432, 14),
            }
            pins = [
                (527, 2, 85, {}),
                (530, 5, 961, {}),
                (526, 2, 7000, {3113: "<float>0</float>"}),
                (526, 2, 7001, {}),
            ]
            exposed = (961, 7000, 7001, 85)
        fields[2390] = f"<string>{label}</string>"
        fields[3184] = "<array>" + "".join(_enum(509, p) for p in exposed) + "</array>"
        objects.append(_obj(ref, cls, cls, number, fields))
        members.append(f'<BACoid id="{cls}">{number}</BACoid>')
        layout.append(_struct(("float", 0), ("float", 0), ("unsignedShort", 9)))
        number += 1
        for cid, typ, port, props in pins:
            objects.append(
                _obj(f"{ref}.{typ}_{number}", cid, typ, number, {**props, 3365: _enum(509, port)})
            )
            number += 1
    return "".join(objects), "".join(members), "".join(layout)


def _insertions(blocks, order, request, proof, demand, valve):
    """Schedule only the four new primitives. Never sort existing feedback paths."""
    n = len(blocks)
    at = order.index(valve)
    # The editor groups last values and inputs before ascending scans
    # of ready logic, then outputs. A drop in index starts the next scan.
    start = 0
    while start < at and blocks[order[start]]["class_id"] in {"538", "556", "526", "528", "530"}:
        start += 1
    end = at
    while end > start and blocks[order[end - 1]]["class_id"] in {"555", "527", "529", "531"}:
        end -= 1
    if any(order.index(i) >= end for i in (request, proof, demand)) or order.index(proof) >= start:
        # An interleaved diagram has no separate input and output phases.
        return {at: list(range(n, n + 4))}

    def ready_after(driver):
        pos = max(start, order.index(driver))
        while pos + 1 < end and order[pos] < order[pos + 1]:
            pos += 1
        return pos + 1

    command = ready_after(request)
    status = ready_after(proof)
    limit = max(command, ready_after(demand))
    slots = {}
    for offset, pos in enumerate((command, status, limit, max(status, limit))):
        slots.setdefault(pos, []).append(n + offset)
    return slots


def prepare(source: bytes):
    a = CafArchive(source)
    copier = CafConstantCopies(a)
    ref, root = _one(
        ((k, o) for k, o in a.objects.items() if o.get("classid") == "575"), "main diagram"
    )
    _identity(root, ref, "575")
    if not _value(root, 3671, "string", "10.7.1.13"):
        raise ValueError("Unrecognized application standard version.")
    if any(
        ref != k + "/575_" + str(root.get("objectid"))
        for k, obj in a.objects.items()
        if obj.get("classid") == "194"
    ):
        raise ValueError("Main diagram does not belong to the local controller.")
    g = copier.graph.diagram(ref)
    b = g["blocks"]
    n = len(b)
    order = g["execution_order"]
    if not g["observed_version"] or n + 4 > 65535 or len(g["connections"]) + 6 > 65535:
        raise ValueError("Unsupported main diagram version or size.")
    (proof, p), (fan, f), (valve, v) = _points(a, g)

    def driver(idx, cls, code, pin):
        wire = _one((w for w in g["connections"] if w["raw"][2:] == [idx, 7000]), "direct command")
        src = wire["raw"][0]
        if (
            b[src]["class_id"] != cls
            or b[src]["class_version"] != "1.0"
            or not _value(a.objects[b[src]["ref"]], 3670, "enum", code, set="432")
            or wire["raw"][1] != pin
            or wire["continuation"] != {"flag": False, "text": ""}
        ):
            raise ValueError("Unrecognized driver or interlock already installed.")
        return wire, src

    _, request = driver(fan, "592", 656, 85)
    wire, demand = driver(valve, "536", 6653, 8001)
    for index, port, cls in [
        (proof, 8000, "529"),
        (request, 85, "529"),
        (fan, 7000, "528"),
        (demand, 8001, "527"),
        (valve, 7000, "526"),
    ]:
        _pin(a, b[index], port, cls)
    if order.index(request) >= order.index(fan):
        raise ValueError("Fan request must execute before the relay.")
    if any(order.index(i) >= order.index(valve) for i in (request, proof, demand)):
        raise ValueError("Both fan signals and demand must execute before the valve.")
    first = copier._allocation()
    if first + 19 > MAX_ID:
        raise ValueError("Insufficient free object identities.")
    new, members, layout = _blocks(ref, first)
    wires = [
        [request, 85, n, 50083],
        [proof, 8000, n + 1, 50083],
        [n, 85, n + 2, 961],
        [demand, 8001, n + 2, 7001],
        [n + 1, 85, n + 3, 961],
        [n + 2, 85, n + 3, 7001],
    ]
    props = _properties(root)
    edits = []

    def append(pid, kind, text):
        e = _collection(props, pid, kind)
        copier._outer(e)
        end = a._spans[id(e)][1]
        edits.append((end, end, text.encode()))

    append("3375", "array", members)
    append("3383", "listof", layout)
    append("3118", "array", "".join(_struct(*[("unsignedShort", x) for x in row]) for row in wires))
    append("3384", "listof", _struct(("boolean", "false"), ("string", "")) * len(wires))
    slots = _insertions(b, order, request, proof, demand, valve)
    sequence = _collection(props, "3117", "array")
    expected_order = order.copy()
    for at, indices in sorted(slots.items(), reverse=True):
        ins = copier._outer(sequence[at])[0]
        expected_order[at:at] = indices
        edits.append(
            (ins, ins, "".join(f"<unsignedShort>{i}</unsignedShort>" for i in indices).encode())
        )
    old = _collection(props, "3118", "array")[wire["index"]]
    edits.extend([copier._leaf(old[0][0], str(n + 3)), copier._leaf(old[1][0], "85")])
    end = max(
        copier._outer(obj)[1] for k, obj in a.objects.items() if k == ref or k.startswith(ref + ".")
    )
    edits.append((end, end, new.encode()))
    result = a._copy_xml(_splice(a.xml, edits))
    after = CafArchive(result)
    actual = CafGraph(after).diagram(ref)
    expected = [c["raw"] for c in g["connections"]]
    expected[wire["index"]] = [n + 3, 85, valve, 7000]
    if (
        len(after.objects) != len(a.objects) + 20
        or len(actual["blocks"]) != n + 4
        or actual["execution_order"] != expected_order
        or any(
            expected_order.index(src) >= expected_order.index(dst)
            for src, _, dst, _ in [*wires, expected[wire["index"]]]
        )
        or [c["raw"] for c in actual["connections"]] != expected + wires
        or _points(after, actual) != ((proof, p), (fan, f), (valve, v))
    ):
        raise ValueError("Interlock copy failed graph or hardware readback.")
    plan = dict(
        offline_only=True,
        profile=PROFILE,
        source_sha256=a.hash,
        result_sha256=after.hash,
        fan_request=f,
        fan_status=p,
        heating_output=v,
        previous=wire["raw"],
        updated=expected[wire["index"]],
        additional_wires=wires,
        added_blocks=[item["name"] for item in actual["blocks"][n:]],
        field_transfer=False,
        physical_verification=False,
    )
    plan["review_sha256"] = seal(plan)
    return result, plan


def reviewed_copy(archive: CafArchive, request: FanProofReview):
    """Rebuild from the immutable source, rejecting a stale review before export."""
    if archive.hash != request.source_sha256:
        raise ValueError("CAF source hash changed. Review the open archive again.")
    result, plan = prepare(archive.original)
    if isinstance(request, FanProofExport) and request.review_sha256 != plan["review_sha256"]:
        raise ValueError("Fan proof plan changed. Review the edit again.")
    return result, plan
