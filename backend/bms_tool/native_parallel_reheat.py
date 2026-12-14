"""Identify a discrete parallel fan and its independent physical proof in a release-62 drawing."""

from bacpypes3.primitivedata import CharacterString, Enumerated, ObjectIdentifier, TagClass

from .moi_application import _atomic, _expect
from .moi_identity import MoiIdentity, sha
from .moi_parameters import ParameterApplication
from .native_inline_monitor import MODELS, _reheat_sources, single
from .native_inputs import record_instance


def _local(app, block, key, point):
    ref = app.reader.scalar(point, 32527)
    tags = block["properties"].get(key, {}).get("tags", [])
    if not isinstance(ref, str) or not ref.startswith(app.ref + "/") or len(tags) != 6:
        raise ValueError("A unique local physical reference is required.")
    for i, kind, num in (
        (0, TagClass.opening, 3),
        (2, TagClass.opening, 4),
        (3, TagClass.closing, 4),
        (5, TagClass.closing, 3),
    ):
        _expect(tags[i], kind, num)
    if (
        str(_atomic(tags[1], CharacterString)) != ref
        or int(_atomic(tags[4], Enumerated)) != 85
        or record_instance(app, block) != record_instance(app, point)
    ):
        raise ValueError("The control block and the local physical point disagree.")


def topology(app, graph):
    """Keep the existing two-output inline profile separate. Only a checked relay can be excluded."""
    read = app.reader.scalar
    if (
        app.reader.errors
        or app.summary()["format_versions"] != {"acs": 62, "dmcs": 62}
        or app.summary()["model"] not in MODELS
    ):
        raise ValueError("The parallel profile requires a supported release-62 terminal.")

    def point(cid, name, terminal, pin, number, oid):
        p = single(
            (r for r in app.records if r["class_id"] == cid and read(r, 2390) == name),
            f"Expected one local {name}.",
        )
        if (
            (read(p, 31), read(p, pin), read(p, 931), read(p, 4), read(p, 46))
            != (terminal, number, 83, "On", "Off")
            or read(p, 75) != str(ObjectIdentifier((oid, record_instance(app, p))))
            or any(
                r is not p
                and r["class_id"] in ((240, 242) if cid == 242 else (239, 241, 251))
                and read(r, pin) == number
                for r in app.records
            )
        ):
            raise ValueError(f"Unverified binary point, polarity or terminal conflict for {name}.")
        return p

    command = point(239, "SF-C", "BO OUT1", 990, 1, 4)
    proof = point(242, "SF-S", "UI IN2", 519, 2, 3)
    points = _reheat_sources(app, graph, fan_output=command)
    if (
        read(command, 518) != 0
        or read(points["duct"], 519) != 1
        or read(points["duct"], 31) != "UI IN1"
    ):
        raise ValueError("Unrecognized supply fan output or discharge temperature assignment.")
    blocks = graph["blocks"]
    order = graph["execution_order"]
    if sorted(order) != list(range(len(blocks))):
        raise ValueError("Incomplete fan program execution order.")

    def member(cid, fn, name=None):
        block = single(
            (
                b
                for b in blocks
                if b["class_id"] == cid
                and (name is None or b["name"] == name)
                and read(app.reader.records[b["ref"]], 3670) == fn
            ),
            "The parallel program needs one matching root block.",
        )
        return block, app.reader.records[block["ref"]]

    sf, src = member(556, 790, "SF-S")
    out, dst = member(555, 693, "SF-C")
    valve, heat = member(555, 689, "HTG-O")
    gate, _ = member(592, 656)
    select, _ = member(540, 83)
    enable, _ = member(592, 711)
    _local(app, src, 3399, proof)
    _local(app, dst, 3672, command)
    _local(app, heat, 3672, points["valve"])

    def typed(block, cid, pin):
        candidates = (
            r
            for ref, r in app.reader.records.items()
            if ref.rpartition(".")[0] == block["ref"] and read(r, 3365) == pin
        )
        child = single(candidates, "Missing or ambiguous fan pin.")
        if (child["class_id"], read(child, 74), read(child, 931)) != (cid, 2, 647):
            raise ValueError("The fan program requires two-state Off/On ports.")
        return child

    for block, cid, pin in (
        (sf, 529, 8000),
        (select, 529, 8001),
        (gate, 528, 513),
        (gate, 529, 85),
        (out, 528, 7000),
    ):
        typed(block, cid, pin)

    def connection(a, x, b, y):
        actual = [
            (w["source_ref"], w["source_port"])
            for w in graph["connections"]
            if w["target_ref"] == b["ref"] and w["target_port"] == y
        ]
        if actual != [(a["ref"], x)]:
            raise ValueError("The original enable, fan request or relay wiring differs.")

    connection(enable, 85, select, 7008)
    connection(select, 8001, gate, 513)
    connection(gate, 85, out, 7000)
    rank = [order.index(b["index"]) for b in (sf, enable, select, gate, valve, out)]
    if rank != sorted(rank):
        raise ValueError("The independent status and fan request must precede the valve.")
    return {**points, "fan_command": command, "fan_status": proof}, {
        "fan_request": (gate["index"], 85),
        "fan_proof": (sf["index"], 8000),
    }


def inspect(files):
    effective, _ = ParameterApplication(files[3], files[11], files[12]).compile()
    app = MoiIdentity(effective)
    root = single((r for r in app.records if r["class_id"] == 575), "Expected one root.")
    graph = app.reader.diagram(app.reader.scalar(root, 32527), retained_activity_refs=True)
    points, signals = topology(app, graph)
    return {
        "profile": "native-parallel-fan-inputs/1",
        "effective_sha256": sha(app.data),
        "points": {name: app.reader.scalar(p, 75) for name, p in points.items()},
        "signals": signals,
        "physical_proof_verified": False,
        "writes": 0,
    }
