"""Verify explicitly coordinated network inputs independently of a clock transfer."""

from . import native_heating_flow_handoff as flow_hold
from .native_inline_window import check_unoccupied


async def observe_grouped_inputs(native, session, intent, request_key):
    """Read only the inputs selected in a verified grouped transfer receipt."""
    from .native_window_observation import identity_budget

    if request_key not in ("grouped_request", "valve_request"):
        raise ValueError("Select the network inputs of the reviewed grouped application.")
    request = intent[request_key]
    schedule = request.get("scheduled_reissue_object")
    auto = request.get("auto_reissue_object")
    local = request.get("local_unoccupied_module")
    flow = request.get("heating_flow_hold")
    if (flow is not None) is not intent.get("heating_flow_owner_confirmed", False):
        raise ValueError("The heating flow handoff confirmation is inconsistent.")
    if (auto or local or flow is not None) and (not schedule or auto == schedule):
        raise ValueError("The receipt must identify distinct coordinated inputs.")
    if not schedule:
        return {"read_only": True, "status": "not-coordinated", "inputs": [], "missed_reads": []}
    bound = {
        **intent,
        "scheduled_reissue_object": schedule,
        "auto_reissue_object": auto,
        "heating_flow_hold": flow,
        "local_unoccupied_module": local,
    }
    properties = (
        "object-name",
        "priority-array",
        "present-value",
        "relinquish-default",
        "reliability",
        "out-of-service",
        "state-text",
        "units",
    )
    missed = []
    identity = intent["identity"]
    with identity_budget(session, intent, "controller-time", missed=missed):
        session["slow_identity_properties"] |= frozenset(
            (obj, key)
            for obj in (schedule, auto, flow.get("object") if flow else None)
            if obj
            for key in properties
        )
        try:
            if (await native.identity(session, identity["device"]))[0] != identity:
                raise ValueError("The controller identity changed before command verification.")
            report = await observe_coordinated_inputs(native, session, bound)
        except (ValueError, TimeoutError, OSError) as exc:
            report = {
                "read_only": True,
                "status": "unconfirmed",
                "inputs": [],
                "error": (str(exc) or type(exc).__name__)[:200],
            }
        native.path._guard(session)
        if session.get("ignored_router_packets", 0):
            raise ValueError("The route changed while checking network inputs.")
    return {**report, "missed_reads": missed}


async def check_auto(native, session, oid, name, slots):
    """Only a single Auto command and the same labeled local fallback qualify."""
    read = native.path._read
    if (
        name != "SYSTEM-MODE"
        or len(slots) != 16
        or any(getattr(slots[i], "_choice", None) != "null" for i in range(15))
        or getattr(slots[15], "_choice", None) != "unsigned"
        or int(slots[15].unsigned) != 6
        or bool(await read(session, oid, "out-of-service"))
        or int(await read(session, oid, "reliability")) != 0
        or int(await read(session, oid, "present-value")) != 6
        or int(await read(session, oid, "relinquish-default")) != 6
    ):
        raise ValueError("The reviewed priority 16 Auto input or its fallback has changed.")
    labels = list(await read(session, oid, "state-text"))
    if len(labels) < 6 or str(labels[5]).strip().casefold() != "auto":
        raise ValueError("The selected mode does not identify state 6 as Auto.")


async def _observe_one(native, session, oid, mode, *, local=None):
    name, priority, expected = ("SYSTEM-MODE", 16, 6) if mode else ("OCC-SCHEDULE", 15, 2)
    row = dict(object=oid, name=name, priority=priority, expected=expected, status="unconfirmed")
    read = native.path._read
    actual = str(await read(session, oid, "object-name"))
    if actual != name:
        raise ValueError("The network input name changed after restart.")
    slots = list(await read(session, oid, "priority-array"))
    if len(slots) != 16 or any(getattr(slot, "_choice", None) is None for slot in slots):
        raise ValueError("Cannot verify all network command slots after restart.")
    active = [i for i, slot in enumerate(slots, 1) if slot._choice != "null"]
    row["active_priorities"] = active
    if local:
        from .native_inline_local_occupancy import confirm

        row.update(await confirm(native, session, local, slots, after_restart=True))
        return row
    check = check_auto if mode else check_unoccupied
    if not active:
        # The fallback can mask a cleared command. Record it separately and
        # never infer that a reissue is currently appropriate.
        if bool(await read(session, oid, "out-of-service")) or int(
            await read(session, oid, "reliability")
        ):
            raise ValueError("The restarted network input is unavailable.")
        row["present_value"] = int(await read(session, oid, "present-value"))
        row["default"] = int(await read(session, oid, "relinquish-default"))
        labels = list(await read(session, oid, "state-text"))
        label = "auto" if mode else "unoccupied"
        if (
            row["present_value"] == row["default"] == expected
            and len(labels) >= expected
            and str(labels[expected - 1]).strip().casefold() == label
        ):
            row["status"] = "cleared"
        else:
            row["status"] = "changed"
    elif (
        active != [priority]
        or slots[priority - 1]._choice != "unsigned"
        or int(slots[priority - 1].unsigned) != expected
    ):
        row["status"] = "changed"
    else:
        await check(native, session, oid, actual, slots)
        row["status"] = "present"
    return row


async def observe_coordinated_inputs(native, session, intent):
    """Report the exact command slots. Never write, release, or retry a command."""
    identity = intent["identity"]
    result = {"read_only": True, "status": "unconfirmed", "inputs": []}
    try:
        local = None
        if module := intent.get("local_unoccupied_module"):
            from .native_inline_local_occupancy import binding

            meta, files = native.storage.load(intent["backup_id"])
            if meta["identity"] != identity or meta["target"] != intent["target"]:
                raise ValueError("The occupancy verification backup belongs to another target.")
            local = binding(
                files, intent["compilation"]["root"], intent["scheduled_reissue_object"], module
            )
        for key in ("scheduled_reissue_object", "auto_reissue_object"):
            if oid := intent.get(key):
                mode = key == "auto_reissue_object"
                row = await _observe_one(native, session, oid, mode, local=None if mode else local)
                result["inputs"].append(row)
        if flow := intent.get("heating_flow_hold"):
            hold = flow_hold.HeatingFlowHold.model_validate(flow)
            result["inputs"].append(await flow_hold.inspect(native, session, hold))
        if (await native.identity(session, identity["device"]))[0] != identity:
            result["inputs"] = []
            raise ValueError("The controller identity changed during command verification.")
        if result["inputs"]:
            result["status"] = (
                "present"
                if all(v["status"] == "present" for v in result["inputs"])
                else "owner-check-required"
            )
    except (KeyError, ValueError, TypeError, TimeoutError, OSError, AttributeError) as exc:
        result["inputs"] = []
        result["error"] = (str(exc) or type(exc).__name__)[:200]
    return result
