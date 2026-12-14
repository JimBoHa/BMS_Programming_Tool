"""Verify the existing network inputs of a parallel follower from its native drawing."""

from bacpypes3.primitivedata import (
    Boolean,
    CharacterString,
    Enumerated,
    ObjectIdentifier,
    Real,
    Unsigned,
)

from .moi_application import _atomic, _list
from .native_inline_monitor import single


def follower_inputs(app, graph, master_instance):
    """Read the four saved sources without resolving a device or changing any link."""
    if (
        type(master_instance) is not int
        or not 0 <= master_instance < 4194303
        or master_instance == app.instance
    ):
        raise ValueError("Select the distinct source controller instance.")
    read = app.reader.scalar
    inputs = {}
    result = {}
    for name, cid, fn, expected, local_type in (
        ("MSTRFAN-C", 528, 1362, 4, 19),
        ("MSTRHTG-O", 526, 1363, 1, 2),
        ("MSTRFLOW-S", 528, 6668, 19, 19),
        ("MSTRFLOW-PERCENT", 526, 1371, 2, 2),
    ):
        block = single(
            (b for b in graph["blocks"] if b["name"] == name),
            f"Expected one {name} input on the follower.",
        )
        row = app.reader.records[block["ref"]]
        props = row["properties"]

        def scalar(key, kind, properties=props):
            tags = properties.get(key, {}).get("tags", [])
            return _atomic(single(tags, "Expected one network input value."), kind)

        if (
            row["class_id"] != cid
            or int(scalar(3670, Enumerated)) != fn
            or int(scalar(75, ObjectIdentifier)[0]) != local_type
            or not scalar(2567, Boolean)
            or not scalar(3807, Boolean)
            or int(scalar(3365, Enumerated)) not in range(7000, 8000)
            or any(w["target_ref"] == block["ref"] for w in graph["connections"])
        ):
            raise ValueError(f"Unsupported follower input or competing driver for {name}.")
        link = props.get(748, {}).get("tags", [])
        if len(link) != 4:
            raise ValueError(f"Missing or incomplete source binding for {name}.")
        obj = _atomic(link[0], ObjectIdentifier)
        device = _atomic(link[3], ObjectIdentifier)
        if (
            int(obj[0]) != expected
            or int(obj[1]) == 4194303
            or int(_atomic(link[1], Enumerated)) != 85
            or int(_atomic(link[2], Unsigned)) != 65535
            or tuple(map(int, device)) != (8, master_instance)
        ):
            raise ValueError(f"Unexpected master, object, property or array index for {name}.")
        if cid == 528:
            count, states = (2, 647) if name == "MSTRFAN-C" else (8, 1616)
            if (
                int(scalar(74, Unsigned)) != count
                or int(scalar(931, Enumerated)) != states
                or int(scalar(3113, Enumerated)) != 0
            ):
                raise ValueError(f"Incompatible state range or default for {name}.")
            if name == "MSTRFAN-C" and list(
                map(str, _list(props.get(110, {}).get("tags", []), CharacterString))
            ) != ["Off", "On"]:
                raise ValueError("Expected Off then On for the incoming fan request.")
        elif int(scalar(117, Enumerated)) != 98 or float(scalar(3113, Real)) != 0.0:
            raise ValueError(f"Expected a zero-default percent input for {name}.")
        inputs[name] = block
        result[name] = {
            "source_device": str(device),
            "source_object": str(obj),
            "local_input": read(row, 75),
            "port": int(scalar(3365, Enumerated)),
        }
    if len({v["port"] for v in result.values()}) != len(result):
        raise ValueError("Follower network input ports must be distinct.")
    if len({v["local_input"] for v in result.values()}) != len(result):
        raise ValueError("Follower network input identifiers must be distinct.")
    return inputs, result
