"""Local, full-record CVM application compilation. No live command or field authorization."""

import struct
import zlib
from collections import Counter
from dataclasses import replace

from .caf import CafArchive, Q
from .caf_graph import CafGraph
from .moi_framing import MAX_RECORDS, native_frames
from .moi_identity import MoiIdentity, seal, sha
from .native_caf_export import FOOTER_FIELDS, export_caf
from .native_caf_schema import ReleaseSchema
from .native_cv_target import assign, verify_assignment
from .native_cv_values import check_node, encode_value, uint
from .native_inputs import native_record


def _shape(obj, cid, pid, value, schema):
    definition = schema.property(cid, pid)
    # Enumeration numbers are stored on the wire. For these blocks the editor
    # specializes the generic set with the block's own enumeration declaration.
    if definition.kind == "enum" and value.get("set") not in (None, definition.enum_set):
        # An uploaded saved default can have a blank display set. Only
        # accept the observed release fields, preserving the numeric value.
        if value.get("set") == "" and (cid, pid, definition.enum_set) in (
            (141, 104, "102"),
            (524, 3111, "346"),
        ):
            if cid == 141:
                count = obj.find(f"{Q}property[@id='74']/{Q}data/{Q}unsignedShort")
                if count is None or not (states := uint(count.text, 65535)):
                    raise ValueError("Missing state count for a blank multistate set.")
                uint(value.text, states)
            else:
                uint(value.text, 3)
            return replace(definition, enum_set="")
        if cid in (528, 529) and pid == 3113 and definition.enum_set == "647":
            declared = obj.find(f"{Q}property[@id='931']/{Q}data/{Q}enum")
            if declared is not None and declared.text == value.get("set"):
                return replace(definition, enum_set=declared.text)
            # The editor also emits the generic zero for an unselected enum input.
            if cid == 529 and value.get("set") == "359" and value.text == "0":
                return replace(definition, enum_set="359")
        if (
            cid in (528, 529, 530)
            and pid == 3670
            and definition.enum_set == "433"
            and value.get("set") == "432"
            and value.text == "0"
        ):
            return replace(definition, enum_set="432")
    return definition


def _property(obj, cid, pid, prop, schema):
    check_node(prop, ("id",), group=True)
    if len(prop) != 1 and not (len(prop) == 2 and (cid, pid) in ((251, 31), (528, 3113))):
        raise ValueError("Unexpected number of CAF data entries.")
    values = []
    for row in prop:
        check_node(row, group=True)
        if row.tag != Q + "data" or len(row) != 1:
            raise ValueError("Expected one declared value per data row.")
        values.append(encode_value(row[0], _shape(obj, cid, pid, row[0], schema)))
    if len(values) > 1 and (
        values[0] != values[1]
        or prop[0][0].attrib != prop[1][0].attrib
        or prop[0][0].text != prop[1][0].text
    ):
        raise ValueError("Conflicting duplicate CAF data.")
    return values[0]


def _framed(raw, *, extended=False):
    if extended or len(raw) + 2 > 65535:
        return struct.pack("<HI", 0, len(raw) + 6) + raw
    return struct.pack("<H", len(raw) + 2) + raw


def _build(caf, schema):
    check_node(caf.root, group=True)
    for node in caf.root:
        if node.tag != Q + "object":
            if node.tag != "jobInfo" or len(caf.extra_entries) != 1:
                raise ValueError("Unrecognized CAF metadata.")
            check_node(node, ("contractNumber", "historyEntry", "jobName", "operator"), group=True)
            if len(node) or any(node.attrib.values()):
                raise ValueError("Nonempty CAF job information.")
    if not 2 <= len(caf.objects) < MAX_RECORDS or caf.root[0].get("classid") != "194":
        raise ValueError("Expected a CV Device first and a bounded application.")
    frames = []
    footer = None
    identities = set()
    stats = Counter()
    for ref, obj in caf.objects.items():
        check_node(obj, ("ref", "classid", "classVersion", "objectid"), group=True)
        cid = uint(obj.get("classid"), 1023)
        instance = uint(obj.get("objectid"), 4194303)
        if cid not in schema.classes or schema.classes[cid].get("classVersion") != obj.get(
            "classVersion"
        ):
            raise ValueError(f"Unknown class or version for {cid}.")
        if cid == 127 or (cid, instance) in identities or (cid == 194 and frames):
            raise ValueError("Ambiguous native record identity.")
        identities.add((cid, instance))
        fields = {}
        for prop in obj:
            if prop.tag == Q + "simulationProperty":
                stats["simulation_properties_excluded"] += 1
                continue
            if prop.tag != Q + "property":
                raise ValueError("Unexpected child of CAF object.")
            pid = uint(prop.get("id"), 65535)
            try:
                fields[pid] = _property(obj, cid, pid, prop, schema)
            except (ValueError, OverflowError) as exc:
                raise ValueError(f"Class {cid}, property {pid}: {exc}") from exc
            stats["properties"] += 1
            stats["identical_duplicate_rows"] += len(prop) - 1
        text = obj.find(f"{Q}property[@id='32527']/{Q}data/{Q}string")
        oid = obj.find(f"{Q}property[@id='75']/{Q}data/{Q}BACoid")
        if (
            text is None
            or text.text != ref
            or oid is None
            or oid.text != str(instance)
            or (cid == 194 and (oid.get("id") != "8" or "/" in ref))
            or (cid != 194 and not ref.startswith(caf.root[0].get("ref") + "/"))
        ):
            raise ValueError("CAF reference or object identity disagrees with its fields.")
        if cid == 575:
            if footer is not None or not {3383, 3384} <= fields.keys():
                raise ValueError("Expected one complete root drawing.")
            drawing = [(pid, fields.pop(pid)) for pid in sorted(FOOTER_FIELDS) if pid in fields]
            footer = _framed(native_record(127, instance, drawing), extended=True)
        frames.append(_framed(native_record(cid, instance, fields.items())))
    if footer is None:
        raise ValueError("Missing root control sequence.")
    frames.append(footer)
    data = struct.pack("<H4sHHI", 2, b"MOI\0", 194, 1, len(frames)) + b"".join(frames)
    if len(data) > 8 * 1024 * 1024:
        raise ValueError("Expanded application exceeds the local processing bound.")
    return data, stats


def _compress(raw):
    compressor = zlib.compressobj(level=9, wbits=-15)
    return (
        b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x02\x0b"
        + compressor.compress(raw)
        + compressor.flush()
        + struct.pack("<II", zlib.crc32(raw), len(raw))
    )


def _graphs(caf):
    graph = CafGraph(caf)
    listing = graph.diagrams()
    if listing["errors"] or not listing["diagrams"]:
        raise ValueError("Could not resolve all native CAF diagrams.")
    # Compare topology independently of decimal and Boolean display formatting.
    # The record comparison includes the exact stored values and drawing bytes.
    topology = {}
    for row in listing["diagrams"]:
        item = graph.diagram(row["ref"])
        for block in item["blocks"]:
            block.pop("layout", None)
            block.pop("stored_value", None)
        topology[row["ref"]] = item
    return topology


def _records(data):
    previous = 14
    for _, _, oid, end in native_frames(data, required=True):
        yield oid, data[previous:end]
        previous = end


def _with_reference(raw, reference, release, catalog, schema):
    # Some independently added records follow the drawing table and use UTF-8.
    # Keep the original framing of unchanged records in this optional mode.
    original = MoiIdentity(reference)
    baseline, _ = export_caf(reference, release, catalog, cv=True)
    normalized = _build(CafArchive(baseline), schema)[0]
    old = dict(_records(normalized))
    new = dict(_records(raw))
    if list(old) != list(new) or len(new) != len(original.records):
        raise ValueError("Reference mode requires the identical record identities and order.")
    result = [raw[:14]]
    for oid, record in _records(original.data):
        result.append(record if old[oid] == new[oid] else new[oid])
    return b"".join(result)


def compile_cv(caf_bytes, release, catalog, *, reference=None, inspection=None):
    """Compile an engineering image. Reopen all properties and independently resolve the graph."""
    schema = ReleaseSchema(release, catalog, cv=True)
    source = CafArchive(caf_bytes)
    assignment = None
    if inspection is not None:
        if reference is not None:
            raise ValueError("Use either template assignment or reference layout preservation.")
        _build(source, schema)
        assignment = assign(source, schema, inspection)
    raw, stats = _build(source, schema)
    before = _graphs(source)
    framed = raw if reference is None else _with_reference(raw, reference, release, catalog, schema)
    result = _compress(framed)
    reopened, receipt = export_caf(result, release, catalog, cv=True)
    after = CafArchive(reopened)
    if _build(after, schema)[0] != raw:
        raise ValueError("Reopened application records differ from the encoded fields.")
    if before != _graphs(after):
        raise ValueError("Reopened logic, connections or execution order changed.")
    identity = MoiIdentity(result).summary()
    report = {
        "reference_sha256": sha(reference) if reference is not None else None,
        "profile": "cv-engineering-image/1",
        "caf_sha256": source.hash,
        "native_sha256": sha(framed),
        "image_sha256": sha(result),
        "image_bytes": len(result),
        "release_sha256": receipt["release_sha256"],
        "catalog_sha256": receipt["catalog_sha256"],
        "database_version": schema.database,
        "model": identity["model"],
        "instance": identity["instance"],
        "name": identity["name"],
        "objects": len(source.objects),
        "diagrams": len(before),
        "connections": sum(len(g["connections"]) for g in before.values()),
        **stats,
        "field_writes": False,
        "runtime_verified": False,
    }
    if assignment is not None:
        report["assignment"] = verify_assignment(MoiIdentity(result), assignment, inspection)
    report["review_sha256"] = seal(report)
    return result, report
