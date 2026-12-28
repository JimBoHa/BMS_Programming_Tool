"""Live station checks for a separately selected parallel fan observation."""

from bacpypes3.primitivedata import Boolean, CharacterString, Enumerated, Unsigned


async def fan_at_rest(native, session, points, *, command_only=False):
    """Require a quiet relay, matching independent proof, and an unoverridden output."""
    if command_only and "fan_status" in points:
        raise ValueError("An installed fan contact cannot be ignored.")
    for key, name, terminal, pin, number in (
        ("fan_status", "SF-S", "UI IN2", 519, 2),
        ("fan_command", "SF-C", "BO OUT1", 990, 1),
    ):
        if key == "fan_status" and command_only:
            continue
        obj = points[key]
        for pid, kind, expected in (
            (77, CharacterString, name),
            (31, CharacterString, terminal),
            (pin, Unsigned, number),
            (931, Enumerated, 83),
            (4, CharacterString, "On"),
            (46, CharacterString, "Off"),
            (84, Enumerated, 0),
            (81, Boolean, False),
            (103, Enumerated, 0),
            (85, Enumerated, 0),
        ):
            if await native.input_atomic(session, obj, pid, kind) != expected:
                raise ValueError(f"Check the parallel fan {name} property {pid} before transfer.")
        flags = list(await native.path._read(session, obj, "status-flags"))
        if len(flags) != 4 or any(flags):
            raise ValueError(f"Unhealthy parallel fan point {name}.")
    relay = points["fan_command"]
    if int(await native.input_atomic(session, relay, 518, Enumerated)) != 0:
        raise ValueError("The parallel fan relay configuration differs from its capture.")
    slots = list(await native.path._read(session, relay, "priority-array"))
    if (
        len(slots) != 16
        or any(getattr(v, "_choice", None) != "null" for v in slots[:15])
        or getattr(slots[-1], "_choice", None) != "enumerated"
        or int(slots[-1].enumerated) != 0
    ):
        raise ValueError("The parallel fan needs an inactive automatic output with no override.")
    return {"fan_command": 0} if command_only else {"fan_command": 0, "fan_status": 0}
