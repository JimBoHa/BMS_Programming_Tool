"""Verify an observed parallel application at the point of connecting its valve."""

from .moi_identity import sha
from .native_inline_sequence import _wire
from .native_snapshot_restore import records


def drawing_changes(observed, controlled, graph, proof):
    """Accept only the reproducible root-wire change from compare_pair."""
    from .native_heat_proof import zone_floating

    before, after = records(observed), records(controlled)
    layout = graph["activity_layout"]
    changed = {k for k in before if k in after and before[k]["sha256"] != after[k]["sha256"]}
    if (
        proof["destination"] != "HTG-O"
        or proof["fan_wiring_unchanged"] is not True
        or proof["changed_connections"] != 1
        or sha(observed.data) != proof["observed_sha256"]
        or sha(controlled.data) != proof["controlled_sha256"]
        or graph["shadow"] is not False
        or graph["old_wires_replaced"] != 1
        or graph["verified_native_structure"] is not True
        or (graph["valve_wiring"]["output_type"] != "analog" and not zone_floating(graph))
        or layout["flattened_schedule_verified"] is not True
        or layout["record_order"] != "parent-first"
        or layout["root_members"] > 200
        or layout["largest_activity_members"] > 200
        or layout["record_count"] != len(after)
        or len(after) > 2550
        or not 0 < graph["added_records"] <= 1300
        or len(set(graph.get("fan_converters", [])))
        != (
            0
            if graph.get("heat_proof") == "inline-unused-fan"
            else 2
            if graph.get("heat_proof") in ("fan-status", "fan-command")
            else 6
        )
        or list(before) != list(after)
        or len(changed) != 1
        or len(controlled.data) - len(observed.data)
        != len(_wire(*proof["after"])) - len(_wire(*proof["before"]))
        or proof["before"][2:] != proof["after"][2:]
        or proof["before"][:2] == proof["after"][:2]
    ):
        raise ValueError("The parallel fan connection must change only the observed valve wire.")
    key = next(iter(changed))
    if (
        before[key]["class_id"] != 575
        or before[key]["offset"] != observed.reader.records[graph["root_ref"]]["offset"]
    ):
        raise ValueError("The parallel fan valve connection must be on the original root.")
    return changed, None, [{"before": proof["before"], "after": proof["after"]}]
