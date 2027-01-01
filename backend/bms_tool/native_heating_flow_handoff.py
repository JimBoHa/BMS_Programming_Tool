"""A coordinated operator command during the two stages of a parallel reheat upgrade.

This is read-only. A receipt records the command the owner agreed to preserve. The
actual priority array is authoritative after restart, even if the value looks right.
"""

from typing import Annotated

from pydantic import Field, model_validator

from .models import StrictModel

Cfm = Annotated[float, Field(strict=True, gt=0, allow_inf_nan=False)]
NAME = "HTG-MAXFLOW"


class HeatingFlowHold(StrictModel):
    object: str = Field(pattern=r"^analog-value,(0|[1-9][0-9]{0,6})$")
    operator_cfm: Cfm
    default_cfm: Cfm

    @model_validator(mode="after")
    def reduced_flow(self):
        if int(self.object.split(",")[1]) > 4194302 or self.operator_cfm >= self.default_cfm:
            raise ValueError("Select a lower priority 8 heating flow than the saved default.")
        return self


def selection(options):
    hold = getattr(options, "heating_flow_hold", None)
    if hold is None:
        return None
    # The observation binds the measured history. Valve review inherits that
    # same history through the receipt rather than selecting another copy.
    if getattr(options, "observation_receipt_id", None):
        history = options.routed_valve_reads and options.fan_history_binding_sha256 is None
    else:
        history = (
            getattr(options, "combined_observation", False) and options.fan_history_binding_sha256
        )
    if not (
        isinstance(hold, HeatingFlowHold)
        and options.scheduled_reissue_object
        and options.parallel_fan
        and history
        and options.slow_routed_transfer
        and options.dnet
        and options.router
        and not options.auto_reissue_object
        and not options.local_unoccupied_module
        and not getattr(options, "prior_parallel", None)
        and not getattr(options, "previous_valve", None)
        and not getattr(options, "recovered_valve_receipt_id", None)
        and getattr(options, "heat_proof", "fan-status") == "fan-status"
        and getattr(options, "combined_observation", True)
    ):
        raise ValueError("Select a routed fan-status upgrade and its Unoccupied schedule.")
    return hold


def confirm(options, accepted):
    if (selection(options) is not None) is not accepted:
        raise ValueError("Confirm the reviewed heating flow handoff with the command owner.")


def warning(options):
    hold = selection(options)
    if not hold:
        return ""
    return (
        f"Coordinate {NAME} {hold.object} with the command owner before transfer. "
        f"Priority 8 holds {hold.operator_cfm:g} CFM. Restart may clear this command and "
        f"return to {hold.default_cfm:g} CFM. Recheck all priorities on both devices. "
        "This operation cannot restore an override. "
    )


def match_observation(options, request, graph):
    hold = selection(options)
    if request.get("heating_flow_hold") != (hold.model_dump() if hold else None) or (
        hold
        and (
            graph.get("heat_proof") != "fan-status"
            or not graph.get("fan_history")
            or not request.get("fan_history_binding_sha256")
            or options.scheduled_reissue_object != request.get("scheduled_reissue_object")
        )
    ):
        raise ValueError("Use the same heating flow hold and schedule as the observation.")


def _signature(slots):
    if len(slots) != 16 or any(getattr(v, "_choice", None) is None for v in slots):
        raise ValueError("Cannot verify all 16 heating flow priorities.")
    return tuple((v._choice, float(v.real) if v._choice == "real" else None) for v in slots)


async def inspect(native, session, hold, slots=None):
    """Compare the owner slot, effective value and fallback without issuing a command."""
    read = native.path._read
    oid = hold.object
    if slots is None:
        slots = list(await read(session, oid, "priority-array"))
    before = _signature(slots)
    if (
        str(await read(session, oid, "object-name")) != NAME
        or int(await read(session, oid, "units")) != 84
        or bool(await read(session, oid, "out-of-service"))
        or int(await read(session, oid, "reliability")) != 0
    ):
        raise ValueError("The reviewed heating flow point is unavailable or different.")
    active = [i for i, value in enumerate(slots, 1) if value._choice != "null"]
    value = float(await read(session, oid, "present-value"))
    default = float(await read(session, oid, "relinquish-default"))
    if before != _signature(list(await read(session, oid, "priority-array"))):
        raise ValueError("Heating flow priorities changed during inspection.")
    status = "changed"
    if default == hold.default_cfm:
        if not active and value == default:
            status = "cleared"
        elif (
            active == [8]
            and slots[7]._choice == "real"
            and float(slots[7].real) == hold.operator_cfm == value
        ):
            status = "present"
    return dict(
        object=oid,
        name=NAME,
        priority=8,
        expected=hold.operator_cfm,
        present_value=value,
        default=default,
        expected_default=hold.default_cfm,
        active_priorities=active,
        status=status,
    )
