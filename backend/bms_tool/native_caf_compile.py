"""Compile guarded changes onto their original native records, then reconstruct and compare the CAF."""

from collections import defaultdict

from bacpypes3.pdu import PDUData
from bacpypes3.primitivedata import Boolean, Real, Tag, Unsigned

from .caf import CafArchive, Q
from .caf_execution_order import CafExecutionOrder
from .caf_graph import CafGraph, _record
from .moi_application import _atomic
from .moi_boolean_defaults import CLASSES as BOOLEAN_BLOCKS
from .moi_identity import MoiIdentity, seal, sha
from .moi_signal_defaults import CLASSES as REAL_BLOCKS
from .moi_signal_defaults import encoded_value
from .native_caf_delta import difference
from .native_caf_export import engineering_records, export_caf
from .native_caf_workflow import effective_source
from .native_inputs import archive as frame_archive
from .native_inputs import encoded, replace_properties

PROFILE = "native-caf-reviewed-copy/1"


def patch_value(app, prop, slots):
    """Copy the original tag bytes around the selected leaves, including native width choices."""
    data = app.data[prop["value_start_offset"] : prop["value_end_offset"] - 1]
    packet = PDUData(data)
    result = bytearray()
    changed = []
    for i in range(len(prop["tags"])):
        start = len(data) - len(packet.pduData)
        t = Tag.decode(packet)
        end = len(data) - len(packet.pduData)
        if i in slots:
            datatype, value = slots[i]
            before = _atomic(t, datatype)
            new_tag = Tag.decode(PDUData(value))
            after = _atomic(new_tag, datatype)
            cast = float if datatype == Real else bool if datatype == Boolean else int
            changed.append({"slot": i, "old": cast(before), "new": cast(after)})
            result.extend(value)
        else:
            result.extend(data[start:end])
    if packet.pduData or any(i >= len(prop["tags"]) for i in slots):
        raise ValueError("A changed value does not match the native tag layout.")
    return bytes(result), changed


def real(text):
    wire, _ = encoded_value(text)
    return (Real, b"\x44" + wire)


def uint(n):
    return (Unsigned, encoded(Unsigned(n)))


def positions(old, new):
    a, b = old[0][0], new[0][0]
    if a.tag != Q + "listof" or b.tag != a.tag or len(a) != len(b):
        raise ValueError("Only positions of existing drawing members can be compiled.")
    slots = {}
    for i, (p, q) in enumerate(zip(a, b, strict=True)):
        left, right = (_record(v, ("float", "float", "unsignedShort")) for v in (p, q))
        if left[2] != right[2]:
            raise ValueError("The drawing style field must be preserved.")
        for coord in range(2):
            if real(left[coord]) != real(right[coord]):
                slots[5 * i + 1 + coord] = real(right[coord])
    return slots


def graph_edits(before, after, changes):
    old_graph, new_graph = CafGraph(before), CafGraph(after)
    rewires, slots, orders = [], {}, []
    for ref, pid, _, _ in changes:
        if before.objects[ref].get("classid") not in ("536", "575") or pid not in (3117, 3118):
            continue
        old, new = old_graph.diagram(ref), new_graph.diagram(ref)
        if pid == 3117:
            proposed = new["execution_order"]
            orders.append((ref, proposed))
            slots[ref, pid] = {
                i: uint(n)
                for i, (o, n) in enumerate(zip(old["execution_order"], proposed, strict=True))
                if o != n
            }
        else:
            orig, edited = old["connections"], new["connections"]
            if len(orig) != len(edited):
                raise ValueError("Source rewiring requires the existing wire table length.")
            field = {}
            for i, (o, n) in enumerate(zip(orig, edited, strict=True)):
                if o["raw"] == n["raw"]:
                    continue
                if o["raw"][1:] != n["raw"][1:]:
                    raise ValueError("Only an existing wire's source block may be reassigned.")
                rewires.append(
                    dict(diagram_ref=ref, wire_index=i, old=o["raw"], source_ref=n["source_ref"])
                )
                field[6 * i + 1] = uint(n["raw"][0])
            slots[ref, pid] = field
    # Reuse Studio's compatible-source, observed-port, scheduling and cycle checks.
    interim = old_graph.rewire_sources(rewires)[0] if rewires else before.original
    for ref, proposed in orders:
        order = CafExecutionOrder(interim)
        selection = order.inspect(ref)
        request = {
            k: selection[k]
            for k in (
                "source_sha256",
                "diagram_ref",
                "selection_sha256",
                "diagram_sha256",
                "order_property_sha256",
                "original_order",
            )
        }
        interim, _ = order.compile(**request, proposed_order=proposed)
    return slots


def compile_copy(application, release, catalog, edited, static=None, dynamic=None):
    effective = effective_source(application, static, dynamic)
    baseline, _ = export_caf(effective, release, catalog)
    original, candidate = CafArchive(baseline), CafArchive(edited)
    changes = difference(original, candidate)
    rows, replace = [], defaultdict(dict)
    leaves = 0
    app = MoiIdentity(effective)
    graphs = graph_edits(original, candidate, changes)
    fields = {app.reader.scalar(r, 32527): (r, props) for r, props in engineering_records(app)}
    for ref, pid, old, new in changes:
        record, props = fields[ref]
        cid = record["class_id"]
        typed = candidate.scalar(new)
        if (ref, pid) in graphs:
            slots = graphs[ref, pid]
        elif cid in REAL_BLOCKS and pid == 3113 and typed and typed["type"] == "float":
            slots = {0: real(typed["text"])}
        elif cid in BOOLEAN_BLOCKS and pid == 3113 and typed and typed["type"] == "boolean":
            slots = {0: (Boolean, encoded(Boolean(typed["text"].strip() in ("1", "true"))))}
        elif cid in (536, 575) and pid == 3383:
            slots = positions(old, new)
        else:
            raise ValueError(f"Unsupported native copy change at {ref}, property {pid}.")
        if not slots:
            raise ValueError("CAF changes extend beyond the supported native value leaves.")
        prop = props[pid]
        owner = record if pid in record["properties"] else app.reader.metadata_records[0]
        leaves += len(slots)
        if leaves > 8192:
            raise ValueError("The reviewed property changes exceed 8192 value leaves.")
        new_value, values = patch_value(app, prop, slots)
        for v in values:
            s = v.pop("slot")
            v["field"] = (
                f"member {s // 5} {('x' if s % 5 == 1 else 'y')}"
                if pid == 3383
                else f"wire {s // 6} source index"
                if pid == 3118
                else f"execution slot {s}"
                if pid == 3117
                else "default"
            )
        replace[owner["offset"]][pid] = new_value
        old_value = app.data[prop["value_start_offset"] : prop["value_end_offset"] - 1]
        rows.append(
            {
                "ref": ref,
                "class": cid,
                "property": pid,
                "changed_leaves": len(slots),
                "values": values,
                "before_sha256": sha(old_value),
                "after_sha256": sha(new_value),
                "old": original.scalar(old),
                "new": typed,
            }
        )
    result = effective
    if changes:
        result = frame_archive(
            app,
            [
                replace_properties(app, r, replace[r["offset"]])
                if r["offset"] in replace
                else app.data[r["offset"] : r["end_offset"]]
                for r in app.records
            ],
        )
        reopened = CafArchive(export_caf(result, release, catalog)[0])
        if difference(reopened, candidate):
            raise ValueError("Reopened native output differs from the edited CAF.")
    inputs = dict(
        application=application,
        release=release,
        catalog=catalog,
        static=static,
        dynamic=dynamic,
        edited=edited,
    )
    report = {
        "profile": PROFILE,
        "input_sha256": {k: sha(v) for k, v in inputs.items() if v is not None},
        "baseline_caf_sha256": original.hash,
        "effective_source_sha256": sha(effective),
        "output_sha256": sha(result),
        "encoding": app.summary()["encoding"],
        "changes": rows,
        "property_values_verified": True,
        "field_writes": False,
        "firmware_startup_verified": False,
    }
    return result, {**report, "review_sha256": seal(report)}
