"""Identify an inactive binary input and its exact priority owner."""


def priority_state(priorities, *, verify_inactive_priority_16):
    if len(priorities) != 16:
        raise ValueError("The binary counter has an incomplete priority array.")
    if verify_inactive_priority_16:
        last = priorities[15]
        if (
            not all(getattr(p, "_choice", None) == "null" for p in priorities[:15])
            or getattr(last, "_choice", None) != "enumerated"
            or int(last.enumerated) != 0
        ):
            raise ValueError("Expected only inactive Enumerated zero at priority 16.")
        return {"inactive_priority_16": {"type": "enumerated", "value": 0}}
    if any(getattr(p, "_choice", None) != "null" for p in priorities):
        raise ValueError("The binary counter has a command or an incomplete priority array.")
    return {}
