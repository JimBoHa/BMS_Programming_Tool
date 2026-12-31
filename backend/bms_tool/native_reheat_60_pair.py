"""Check the installed-style connection delta in two local FX release 60 drawings."""

from collections import Counter

from bacpypes3.primitivedata import Unsigned

from .moi_application import _structs
from .moi_identity import MoiIdentity, sha
from .native_snapshot_restore import records, value_bytes


def _edges(row):
    return Counter(
        tuple(map(int, edge)) for edge in _structs(row["properties"][3118]["tags"], (Unsigned,) * 4)
    )


def verify_pair(observation, control, graph, *, parallel):
    """Reopen the exports and inspect the final activity indices and destinations."""
    return _verify(
        observation,
        control,
        graph,
        parallel=parallel,
        release=60,
        model="FX-PCV1630-0",
        valve="floating",
    )


def verify_heat_pair(observation, control, graph):
    """Independently check an explicit heat interlock pair in the exported layout."""
    old = MoiIdentity(observation)
    version = old.summary()["format_versions"]["acs"]
    mode = graph.get("heat_proof")
    valve = graph["valve_wiring"]["output_type"]
    if (
        mode not in ("fan-command", "fan-status", "inline-flow", "inline-unused-fan")
        or (
            mode == "inline-unused-fan"
            and (
                version != 62
                or valve != "analog"
                or old.summary()["model"] != "MS-VMA1630-0"
                or "fan_converters" in graph
            )
        )
        or version not in (60, 62)
        or valve not in ("floating", "analog")
        or graph["parallel_fan"] is not (mode != "inline-flow")
    ):
        raise ValueError("Unrecognized coil proof pair.")
    return _verify(
        observation,
        control,
        graph,
        parallel=graph["parallel_fan"],
        release=version,
        model=old.summary()["model"],
        valve=valve,
    )


def _verify(observation, control, graph, *, parallel, release, model, valve):
    old, new = MoiIdentity(observation), MoiIdentity(control)
    before, after = records(old), records(new)
    extra = after.keys() - before.keys()
    if (
        any(
            app.reader.errors
            or app.summary()["format_versions"] != {"acs": release, "dmcs": release}
            or app.summary()["model"] != model
            for app in (old, new)
        )
        or graph["shadow"]
        or graph["valve_wiring"]["output_type"] != valve
        or graph["candidate_sha256"] != sha(control)
        or len(extra) != (0 if parallel else 1)
        or list(before) != [key for key in after if key not in extra]
    ):
        raise ValueError("Unexpected floating-valve drawing, device or record inventory.")
    for key in extra:
        port = after[key]
        if (
            port["class_id"] != 527
            or new.reader.scalar(port, 2390) != "Inline protected valve command"
            or new.reader.scalar(port, 75) not in graph["added_objects"]
        ):
            raise ValueError("Unexpected protected valve port.")

    changed = [k for k, r in before.items() if after[k]["sha256"] != r["sha256"]]
    allowed = Counter({575: 1}) if parallel else Counter({575: 1, 536: 2})
    if Counter(before[k]["class_id"] for k in changed) != allowed:
        raise ValueError("Unexpected change outside the protected valve calculation.")
    for key in changed:
        x, y = before[key], after[key]
        if x["properties"].keys() != y["properties"].keys():
            raise ValueError("Drawing property inventory changed.")
        props = {p for p in x["properties"] if value_bytes(old, x, p) != value_bytes(new, y, p)}
        if x["class_id"] == 575:
            if props != {3118} or x["offset"] != old.reader.records[graph["root_ref"]]["offset"]:
                raise ValueError("Expected only a root connection change.")
            left, right = _edges(x), _edges(y)
        elif not props or not props.issubset({3117, 3118, 3184, 3375, 3383, 3384}):
            raise ValueError("Unexpected activity change.")
    removed = sorted((left - right).elements())
    added = sorted((right - left).elements())
    if (
        len(removed) != len(added)
        or len(removed) != (1 if parallel else 2)
        or removed != sorted(tuple(e["before"]) for e in graph["control_edges"])
    ):
        raise ValueError("The original heat connections differ from the reviewed drawing.")
    blocks = new.reader.diagram(graph["root_ref"], retained_activity_refs=True)["blocks"]
    destinations = {(555, 7000)}
    if not parallel:
        destinations.add((592, 513))
    changes = []
    for edge in removed:
        dest = edge[2:]
        if any(sum(v for k, v in group.items() if k[2:] == dest) != 1 for group in (left, right)):
            raise ValueError("The valve or enable destination changed or has multiple sources.")
        new_edge = next(e for e in right if e[2:] == dest)
        source, target = blocks[new_edge[0]], blocks[dest[0]]
        port = (target["class_id"], dest[1])
        if (
            port not in destinations
            or (target["class_id"] == 555 and target["name"] != "HTG-O")
            or (source["class_id"] != (562 if parallel else 536))
            or (
                parallel
                and (source["name"] != "Inline protected valve command" or new_edge[1] != 85)
            )
        ):
            raise ValueError("Unexpected protected output connection.")
        destinations.remove(port)
        changes.append({"before": list(edge), "after": list(new_edge)})
    return {
        "observation_sha256": sha(observation),
        "control_sha256": sha(control),
        "connections": changes,
        "local_comparison_only": True,
    }
