"""Identify a parallel fan and its independent physical proof in a release-62 drawing."""

from bacpypes3.primitivedata import (
    CharacterString,
    Enumerated,
    ObjectIdentifier,
    Real,
    TagClass,
    Unsigned,
)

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


def _zone_rows(hierarchy):
    """Check row framing and signal ranges without changing the site's fan policy."""
    tags = hierarchy["properties"].get(3138, {}).get("tags", [])
    if not tags or len(tags) % 13:
        raise ValueError("Expected complete two-input fan hierarchy rows.")
    for offset in range(0, len(tags), 13):
        row = tags[offset : offset + 13]
        for index, level in ((0, 3), (1, 4), (2, 5), (6, 5)):
            _expect(row[index], TagClass.opening, level)
        for index, level in ((5, 5), (9, 5), (10, 4), (12, 3)):
            _expect(row[index], TagClass.closing, level)
        # Each input is a literal state or the native wildcard.
        for start, count in ((3, 7), (7, 2)):
            kind = int(_atomic(row[start], Unsigned))
            value = int(_atomic(row[start + 1], Unsigned))
            if kind != 0 or (value >= count and value != 65535):
                raise ValueError("Invalid zone fan hierarchy input.")
        if int(_atomic(row[11], Unsigned)) not in (0, 1):
            raise ValueError("Expected a two-state fan decision.")


def _zone_activity(app, fan, command, state):
    """Follow the retained zone command through its two-state command hierarchy."""
    nested = app.reader.diagram(fan["ref"], retained_activity_refs=True)
    blocks = nested["blocks"]
    if len(blocks) != 3 or nested["execution_order"] != [0, 1, 2]:
        raise ValueError("Unexpected zone fan activity order.")
    start, switch, end = blocks
    read = app.reader.scalar
    hierarchy = app.reader.records[switch["ref"]]
    if (
        app.reader.records[start["ref"]] is not state
        or app.reader.records[end["ref"]] is not command
        or switch["class_id"] != 543
        or read(hierarchy, 3670) != 10
    ):
        raise ValueError("Expected the original zone state and fan command hierarchy.")
    _zone_rows(hierarchy)
    edges = [
        (w["source_ref"], w["source_port"], w["target_ref"], w["target_port"])
        for w in nested["connections"]
    ]
    if len(edges) != 2 or set(edges) != {
        (start["ref"], 663, switch["ref"], 7000),
        (switch["ref"], 32520, end["ref"], 513),
    }:
        raise ValueError("Unexpected wiring inside the zone fan activity.")
    return switch


def topology(app, graph, *, variable_speed=False, zone_state=False, master_instance=None):
    return _topology(
        app,
        graph,
        variable_speed=variable_speed,
        zone_state=zone_state,
        master_instance=master_instance,
        release=62,
    )


def zone_floating_60(app, graph):
    """Only the FX zone chain with a separate contact and two-wire drive pair."""
    if app.summary()["model"] != "FX-PCV1630-0":
        raise ValueError("Expected the release-60 FX terminal.")
    return _topology(
        app, graph, variable_speed=False, zone_state=True, master_instance=None, release=60
    )


def zone_coil(app, graph, *, release, heat_proof):
    """Validate a fixed-speed zone relay, without inventing a contact input."""
    if heat_proof not in ("fan-status", "fan-command") or release not in (60, 62):
        raise ValueError("Select the installed zone fan proof.")
    if release == 60 and app.summary()["model"] != "FX-PCV1630-0":
        raise ValueError("Expected the release-60 FX terminal.")
    return _topology(
        app,
        graph,
        variable_speed=False,
        zone_state=True,
        master_instance=None,
        release=release,
        zone_proof=heat_proof,
    )


def _topology(app, graph, *, variable_speed, zone_state, master_instance, release, zone_proof=None):
    """Exclude only the checked fan output from the valve and damper inventory."""
    read = app.reader.scalar
    if (
        type(variable_speed) is not bool
        or type(zone_state) is not bool
        or sum((variable_speed, zone_state, master_instance is not None)) > 1
        or app.reader.errors
        or app.summary()["format_versions"] != {"acs": release, "dmcs": release}
        or app.summary()["model"] not in MODELS
    ):
        raise ValueError(f"The parallel profile requires a supported release-{release} terminal.")

    def require_field(row, prop, kind, expected):
        tags = row["properties"].get(prop, {}).get("tags", [])
        try:
            if len(tags) == 1 and _atomic(tags[0], kind) == expected:
                return
        except (ValueError, TypeError):
            pass
        raise ValueError(f"Unverified fan field {prop} or incompatible native datatype.")

    def point(cid, name, terminal, pin, number, oid):
        p = single(
            (r for r in app.records if r["class_id"] == cid and read(r, 2390) == name),
            f"Expected one local {name}.",
        )
        require_field(p, pin, Unsigned, number)
        require_field(p, 931, Enumerated, 83)
        if (
            (read(p, 31), read(p, 4), read(p, 46)) != (terminal, "On", "Off")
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

    if variable_speed:
        command = single(
            (r for r in app.records if r["class_id"] == 241 and read(r, 2390) == "SF-O"),
            "Expected one local fan speed output.",
        )
        require_field(command, 990, Unsigned, 5)
        require_field(command, 117, Enumerated, 98)
        require_field(command, 661, Enumerated, 5)
        if (
            read(command, 31) != "CO OUT5"
            or read(command, 75) != f"analog-output,{record_instance(app, command)}"
            or any(
                r is not command and r["class_id"] in (239, 241, 251) and read(r, 990) == 5
                for r in app.records
            )
        ):
            raise ValueError("Unverified fan speed output or shared terminal.")
        contact = single(
            (r for r in app.records if r["class_id"] == 242 and read(r, 2390) == "SF-S"),
            "Expected an independent current input.",
        )
        current_pin = read(contact, 519)
        if type(current_pin) is not int or current_pin not in (1, 2):
            raise ValueError("Expected independent fan and discharge inputs on IN1 and IN2.")
    else:
        command = point(239, "SF-C", "BO OUT1", 990, 1, 4)
        require_field(command, 518, Enumerated, 0)
        current_pin = 2
    if zone_proof == "fan-command":
        if any(
            r["class_id"] == 242
            or read(r, 2390) == "SF-S"
            or (r["class_id"] == 240 and read(r, 519) == 2)
            for r in app.records
        ):
            raise ValueError(
                "Command proof requires a zone drawing without an independent fan contact."
            )
        proof = None
    else:
        proof = point(242, "SF-S", f"UI IN{current_pin}", 519, current_pin, 3)
    points = _reheat_sources(
        app, graph, fan_output=command, allow_floating=release == 60 or zone_proof == "fan-status"
    )
    duct_pin = 3 - current_pin
    require_field(points["duct"], 519, Unsigned, duct_pin)
    floating = points["valve"]["class_id"] == 251
    if (release == 60 and zone_proof != "fan-command") or floating:
        if zone_proof == "fan-command":
            raise ValueError("Expected a proportional valve for the command-only zone profile.")
        from .native_inline_monitor import floating_valve_configuration

        valve = points["valve"]
        if valve["class_id"] != 251 or floating_valve_configuration(app, valve)["terminals"] != [
            2,
            3,
        ]:
            raise ValueError("This zone fan requires floating heat on OUT2 and OUT3.")
    else:
        require_field(points["valve"], 990, Unsigned, 4)
    if read(points["duct"], 31) != f"UI IN{duct_pin}":
        raise ValueError("Unrecognized supply fan output or discharge temperature assignment.")
    blocks = graph["blocks"]
    order = graph["execution_order"]
    if sorted(order) != list(range(len(blocks))):
        raise ValueError("Incomplete fan program execution order.")

    def member(cid, fn, name=None):
        functions = fn if isinstance(fn, tuple) else (fn,)
        block = single(
            (
                b
                for b in blocks
                if b["class_id"] == cid
                and (name is None or b["name"] == name)
                and read(app.reader.records[b["ref"]], 3670) in functions
            ),
            "The parallel program needs one matching root block.",
        )
        return block, app.reader.records[block["ref"]]

    if proof is not None:
        sf, src = member(556, (614, 790) if zone_state else 790, "SF-S")
        _local(app, src, 3399, proof)
        typed_status = sf
    else:
        typed_status = None
    out, dst = member(555, 694, "SF-O") if variable_speed else member(555, 693, "SF-C")
    valve, heat = member(555, 690 if floating else 689, "HTG-O")
    _local(app, dst, 3672, command)
    _local(app, heat, 3672, points["valve"])

    def port(block, cid, pin):
        candidates = (
            r
            for ref, r in app.reader.records.items()
            if ref.rpartition(".")[0] == block["ref"] and read(r, 3365) == pin
        )
        child = single(candidates, "Missing or ambiguous fan pin.")
        require_field(child, 3365, Enumerated, pin)
        if child["class_id"] != cid:
            raise ValueError("Unexpected port type in the fan path.")
        return child

    def typed(block, cid, pin):
        child = port(block, cid, pin)
        require_field(child, 74, Unsigned, 2)
        require_field(child, 931, Enumerated, 647)
        if 3113 in child["properties"]:
            require_field(child, 3113, Enumerated, 0)

    def connection(a, x, b, y):
        actual = [
            (w["source_ref"], w["source_port"])
            for w in graph["connections"]
            if w["target_ref"] == b["ref"] and w["target_port"] == y
        ]
        if actual != [(a["ref"], x)]:
            raise ValueError("The original enable, fan request or relay wiring differs.")

    def checked(path, signals):
        rank = [order.index(b["index"]) for b in path]
        if rank != sorted(rank):
            raise ValueError("The independent status and fan request must precede the valve.")
        return {**points, "fan_command": command, "fan_status": proof}, signals

    if typed_status is not None:
        typed(typed_status, 529, 8000)
    if variable_speed or zone_state or master_instance is not None:
        if typed_status is not None and any(
            e["target_ref"] == typed_status["ref"] for e in graph["connections"]
        ):
            raise ValueError("Current proof must come directly from the physical input.")
        if sum(e["target_ref"] == out["ref"] for e in graph["connections"]) != 1:
            raise ValueError("The fan output must have exactly one driver.")

    if master_instance is not None:
        from .native_parallel_follower import follower_inputs

        inputs, _ = follower_inputs(app, graph, master_instance)
        fan = inputs["MSTRFAN-C"]
        demand = inputs["MSTRHTG-O"]
        typed(out, 528, 7000)
        connection(fan, 663, out, 7000)
        connection(demand, 663, valve, 7000)
        flow, _ = member(570, 681)
        return checked(
            (sf, fan, demand, flow, valve, out),
            {
                "fan_request": (fan["index"], 663),
                "fan_proof": (sf["index"], 8000),
                "master_heat": (demand["index"], 663),
            },
        )

    select, _ = member(540, 83)
    enable, _ = member(592, 711)
    if zone_state:
        zone, _ = member(536, 6687)
        fan, _ = member(536, 1, "FAN OUTPUT")
        typed(out, 528, 7000)
        demand = port(fan, 529, 8000)
        state = port(fan, 528, 7000)
        require_field(demand, 2390, CharacterString, "FAN-C")
        require_field(demand, 3670, Enumerated, 234)
        require_field(state, 3670, Enumerated, 231)
        switch = _zone_activity(app, fan, demand, state)
        port(switch, 530, 7001)
        for signal in (port(zone, 529, 8000), state, port(switch, 528, 7000)):
            require_field(signal, 74, Unsigned, 7)
            require_field(signal, 931, Enumerated, 408)
        for signal in (port(switch, 529, 32520), demand):
            require_field(signal, 74, Unsigned, 2)
        connection(zone, 8000, select, 7012)
        connection(zone, 8000, fan, 7000)
        connection(fan, 8000, out, 7000)
        if sum(e["target_ref"] == fan["ref"] for e in graph["connections"]) != 1:
            raise ValueError("The fan activity must read only the selected zone state.")
        if order.index(out["index"]) <= order.index(select["index"]):
            raise ValueError("The fan output must follow zone selection.")
        if proof is None:
            path = [order.index(b["index"]) for b in (enable, zone, fan, select, valve)]
            if path != sorted(path):
                raise ValueError("The zone fan decision must precede the valve.")
            return {**points, "fan_command": command}, {"fan_request": (fan["index"], 8000)}
        return checked(
            (sf, enable, zone, fan, select, valve),
            {"fan_request": (fan["index"], 8000), "fan_proof": (sf["index"], 8000)},
        )

    gate, _ = member(592, 656)
    typed(select, 529, 8001)
    typed(gate, 528, 513)
    typed(gate, 529, 85)
    connection(enable, 85, select, 7008)
    connection(select, 8001, gate, 513)
    signals = {"fan_request": (gate["index"], 85), "fan_proof": (sf["index"], 8000)}
    if variable_speed:
        # The selector feeds a last-value block. The PID therefore sees the
        # previous request. Observe all three signals without moving a block.
        previous, _ = member(538, 80)
        fan_loop, _ = member(536, 0, "Heating Fan PID")
        typed(previous, 528, 513)
        typed(previous, 529, 85)

        start = port(fan_loop, 528, 7003)
        require_field(start, 74, Unsigned, 2)
        require_field(start, 2390, CharacterString, "SF-C")
        require_field(port(fan_loop, 527, 8000), 2390, CharacterString, "HTG FAN O")
        target = port(out, 526, 7000)
        require_field(target, 117, Enumerated, 98)
        require_field(target, 3113, Real, 0.0)
        connection(gate, 85, previous, 513)
        connection(previous, 85, fan_loop, 7003)
        connection(fan_loop, 8000, out, 7000)
        signals.update(
            previous_request=(previous["index"], 85), fan_speed=(fan_loop["index"], 8000)
        )
        path = (previous, sf, enable, fan_loop, select, gate, valve, out)
    else:
        typed(out, 528, 7000)
        connection(gate, 85, out, 7000)
        path = (sf, enable, select, gate, valve, out)
    return checked(path, signals)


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
