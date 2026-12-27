"""Prove an explicit Unoccupied fallback behind a Not Set schedule. Read only."""

from bacpypes3.primitivedata import Boolean, CharacterString, Enumerated, ObjectIdentifier

from .native_snapshot_restore import merged

MODULE = r"^524,(0|[1-9][0-9]{0,6})$"
LABELS = ("occupied", "unoccupied", "standby", "not set")


def binding(files, root, schedule, module):
    """Bind the saved module to its one schedule wire and named effective output."""
    app = merged(files)[1]
    read = app.reader.scalar
    parent = app.reader.records.get(root)
    if not parent or parent["class_id"] != 575:
        raise ValueError("The selected occupancy diagram has no unique root.")
    diagram = app.reader.diagram(root, retained_activity_refs=True)
    source = root + ".19_" + schedule.partition(",")[2]
    ref = root + ".524_" + module.partition(",")[2]
    point, block = (app.reader.records.get(key) for key in (source, ref))
    outputs = [r for r in app.records if r["class_id"] == 529 and read(r, 2390) == "EFF-OCC"]
    if (
        not point
        or point["class_id"] != 528
        or read(point, 75) != schedule
        or read(point, 2390) != "OCC-SCHEDULE"
        or not block
        or block["class_id"] != 524
        or read(block, 75) != module
        or len(outputs) != 1
    ):
        raise ValueError("Identify the exact schedule, occupancy module and effective output.")
    saved = block["properties"].get(3111, {}).get("scalar") or {}
    if (
        saved.get("datatype") != "Enumerated"
        or type(saved.get("value")) is not int
        or saved["value"] != 1
    ):
        raise ValueError("The effective saved Default Occupancy must be Unoccupied.")
    output = read(outputs[0], 75)
    if (
        not output
        or not output.startswith("multi-state-value,")
        or output == schedule
        or read(outputs[0], 32527) != ref + ".19_" + output.partition(",")[2]
    ):
        raise ValueError("The effective occupancy output must belong to this module.")
    incoming = [
        (w["source_ref"], w["source_port"])
        for w in diagram["connections"]
        if w["target_ref"] == ref and w["target_port"] == 50208
    ]
    if incoming != [(source, 663)] or any(
        w["target_ref"] == ref and w["target_port"] in (3111, 50209) for w in diagram["connections"]
    ):
        raise ValueError("The occupancy schedule or fallback has different wiring.")
    selected = {
        "module": module,
        "reference": ref,
        "schedule": schedule,
        "effective_output": output,
    }
    override = [
        w for w in diagram["connections"] if w["target_ref"] == ref and w["target_port"] == 3112
    ]
    if override:
        if len(override) != 1 or override[0]["source_port"] != 663:
            raise ValueError("The occupancy override has ambiguous wiring.")
        node = override[0]["source_ref"]
        item = app.reader.records[node]
        oid = read(item, 75)
        if (
            item["class_id"] != 528
            or not isinstance(oid, str)
            or not oid.startswith("multi-state-value,")
            or node != root + ".19_" + oid.partition(",")[2]
            or oid in (schedule, output)
            or read(item, 2390) != "OCC-OVERRIDE"
            or read(item, 74) != 5
            or read(item, 931) != 113
            or read(item, 3807) is not True
            or read(item, 2567) is not True
            or read(item, 3113) != 4
            or any(w["target_ref"] == node for w in diagram["connections"])
        ):
            raise ValueError("The occupancy override does not have an explicit Not Set default.")
        selected["override_input"] = oid
    return selected


async def inactive_override(read, session, oid):
    labels = tuple(str(v).strip().casefold() for v in await read(session, oid, "state-text"))
    slots = list(await read(session, oid, "priority-array"))
    if (
        labels != ("occupied", "unoccupied", "bypass", "standby", "not set")
        or str(await read(session, oid, "object-name")) != "OCC-OVERRIDE"
        or bool(await read(session, oid, "out-of-service"))
        or int(await read(session, oid, "reliability")) != 0
        or len(slots) != 16
        or any(getattr(s, "_choice", None) != "null" for s in slots)
        or int(await read(session, oid, "relinquish-default")) != 5
        or int(await read(session, oid, "present-value")) != 5
    ):
        raise ValueError(
            "The separate occupancy override must be healthy and uncommanded at Not Set."
        )


async def confirm(native, session, selected, slots, *, after_restart=False):
    """Check both the live determination module and the independent effective state."""
    obj, mod, out = (selected[k] for k in ("schedule", "module", "effective_output"))
    read = native.path._read

    def state(values):
        if len(values) != 16 or any(getattr(v, "_choice", None) is None for v in values):
            raise ValueError("Read all 16 schedule priorities.")
        used = [i for i, v in enumerate(values, 1) if v._choice != "null"]
        if not used and after_restart:
            return 4
        if used != [15] or values[14]._choice != "unsigned" or int(values[14].unsigned) != 2:
            raise ValueError("Require only priority 15 Unoccupied on the scheduled input.")
        return 2

    async def prop(pid, kind=Enumerated):
        return await native.input_atomic(session, mod, pid, kind)

    if "override_input" in selected:
        await inactive_override(read, session, selected["override_input"])
    value = state(slots)
    for oid, name in ((obj, "OCC-SCHEDULE"), (out, "EFF-OCC")):
        if (
            str(await read(session, oid, "object-name")) != name
            or bool(await read(session, oid, "out-of-service"))
            or int(await read(session, oid, "reliability")) != 0
        ):
            raise ValueError("The occupancy point identity or quality changed.")
    labels = tuple(str(x).strip().casefold() for x in await read(session, obj, "state-text"))
    if (
        labels != LABELS
        or int(await read(session, obj, "relinquish-default")) != 4
        or int(await read(session, obj, "present-value")) != value
        or str(await prop(75, ObjectIdentifier)) != mod
        or str(await prop(77, CharacterString)) != selected["reference"]
    ):
        raise ValueError("The Not Set schedule or its local occupancy module changed.")
    for pid, expected in (
        (3111, 1),
        (3110, 0),
        (3112, 4),
        (50209, 2),
        (50208, value - 1),
        (50032, 1),
    ):
        if int(await prop(pid)) != expected:
            raise ValueError(f"Unexpected occupancy module state at property {pid}.")
    actual = int(await read(session, out, "present-value"))
    names = list(await read(session, out, "state-text"))
    if (
        bool(await prop(3132, Boolean))
        or not 1 <= actual <= len(names)
        or str(names[actual - 1]).strip().casefold() != "unoccupied"
        or state(list(await read(session, obj, "priority-array"))) != value
        or int(await read(session, obj, "present-value")) != value
        or int(await read(session, obj, "relinquish-default")) != 4
    ):
        raise ValueError("Effective occupancy, bypass timer or schedule ownership changed.")
    if "override_input" in selected:
        await inactive_override(read, session, selected["override_input"])
    return {
        **selected,
        "present_value": value,
        "default": 4,
        "effective": "Unoccupied",
        "local_default": "Unoccupied",
        "status": "present" if value == 2 else "cleared",
    }
