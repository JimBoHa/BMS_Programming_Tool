"""Rehearse a whole native CV application and its local I/O edits against a backup."""

import argparse
import json
import os
from pathlib import Path

from .moi_identity import MoiIdentity, seal, sha
from .moi_parameters import ParameterApplication
from .native_backup_import import MAX_ARCHIVE, MAX_FILE, read_archive
from .native_contact_points import contact_bindings
from .native_inputs import archive
from .native_output_points import bindings
from .native_runtime_io import (
    RuntimeIOEdit,
    _edit_copy,
    local_io_host,
    qualified_io_source,
    retained_cv_identity,
)
from .native_snapshot_restore import records

PROFILE = "cv-whole-application-copy/1"


def _terminals(app, capacity):
    result = {}
    for prefix, by_slot in (("IN", contact_bindings(app, capacity)), ("OUT", bindings(app))):
        for slot, row in sorted(by_slot.items()):
            result[f"{prefix}{slot}"] = {
                "object": app.reader.scalar(row, 75),
                "name": app.reader.scalar(row, 2390),
                "type": row["class_id"],
                "label": app.reader.scalar(row, 31),
            }
    return result


def _check(candidate, original, files, identity):
    a = MoiIdentity(candidate)
    if (
        not retained_cv_identity(a.summary(), identity)
        or a.instance != original.instance
        or a.summary()["name"] != identity["object-name"]
        or a.summary()["format_versions"] != original.summary()["format_versions"]
    ):
        raise ValueError("Use a replacement assigned to this exact Device, name, model and format.")
    if a.reader.errors:
        raise ValueError("The replacement contains undecoded native records.")
    records(a)
    # The new graph is authoritative. Do not merge old terminal assignments or
    # discard a newer saved setting to make a stale application appear to fit.
    replayed, _ = ParameterApplication(candidate, files[11], files[12]).compile()
    if MoiIdentity(replayed).data != a.data:
        raise ValueError("Reapplying the target's saved parameters changes the replacement.")
    capacity, sensors = local_io_host(a, identity)
    return a, capacity, sensors, _terminals(a, capacity)


def _drawing_last(previous, output):
    # Added points must precede the optional final root layout record.
    last = previous.records[-1]
    if last["class_id"] != 127 or not {3383, 3384} <= last["properties"].keys():
        return output
    current = MoiIdentity(output)
    if len(current.records) == len(previous.records):
        return output
    prefix = current.records[:-2]
    layout, new = current.records[-2:]
    if layout["sha256"] != last["sha256"]:
        raise ValueError("Unexpected drawing change during terminal allocation.")
    ordered = [*prefix, new, layout]
    result = archive(current, [current.data[r["offset"] : r["end_offset"]] for r in ordered])
    if [r["sha256"] for r in MoiIdentity(result).records] != [r["sha256"] for r in ordered]:
        raise ValueError("Reordering the drawing changed a native record.")
    return result


def prepare(files, identity, program, *, edits=(), capacity_bytes=None):
    """Build a local copy. The reported size limit applies only to the active File 3."""
    if type(program) is not bytes or not 0 < len(program) <= MAX_FILE:
        raise ValueError("Use a complete native application within the File 3 size bound.")
    if capacity_bytes is not None and (
        type(capacity_bytes) is not int or not 0 < capacity_bytes <= MAX_FILE
    ):
        raise ValueError("Supply a positive, measured File 3 capacity in bytes.")
    if not isinstance(edits, (list, tuple)) or len(edits) > 32:
        raise ValueError("Supply an ordered list of at most 32 terminal edits.")
    current, proof, capacity, _ = qualified_io_source(files, identity, retained_copy=True)
    if not retained_cv_identity(current.summary(), identity):
        raise ValueError("Unqualified retained controller or firmware.")
    before = _terminals(current, capacity)
    records(current)
    output = program
    a, hw, sensors, proposed = _check(output, current, files, identity)
    changes = []
    for request in edits:
        edit = RuntimeIOEdit.model_validate(request)
        result, report = _edit_copy(files, a, {}, hw, sensors, edit)
        output = _drawing_last(a, result)
        if len(output) > MAX_FILE:
            raise ValueError("Edited application exceeds the File 3 size bound.")
        a, hw, sensors, proposed = _check(output, current, files, identity)
        changes.extend(report["changes"])
    diff = [
        {"terminal": name, "before": before.get(name), "after": proposed.get(name)}
        for name in sorted(before.keys() | proposed.keys())
        if before.get(name) != proposed.get(name)
    ]
    report = {
        "profile": PROFILE,
        "identity": dict(identity),
        "source_files": proof["original_file_sha256"],
        "original_records": len(current.records),
        "replacement_records": len(a.records),
        "program_sha256": sha(program),
        "copy_sha256": sha(output),
        "edits": changes,
        "terminal_changes": diff,
        "terminals": proposed,
        "saved_parameter_replay_verified": True,
        "copy_bytes": len(output),
        "active_file3_capacity_bytes": capacity_bytes,
        "fits_active_file3": None if capacity_bytes is None else len(output) <= capacity_bytes,
        "controller_writes": False,
        "activation_verified": False,
        "logic_verified": False,
    }
    return output, report


def _bounded(path, limit):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if not 0 < len(data) <= limit:
        raise ValueError("File is empty or exceeds the review size bound.")
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path)
    parser.add_argument("application", type=Path)
    parser.add_argument("--edits", type=Path)
    parser.add_argument("--file3-capacity", type=int)
    parser.add_argument("--save-copy", type=Path)
    parser.add_argument("--review-sha256")
    args = parser.parse_args(argv)
    if (args.save_copy is None) != (args.review_sha256 is None):
        parser.error("Supply both --save-copy and --review-sha256 to save the reviewed local copy.")
    raw = _bounded(args.backup, MAX_ARCHIVE)
    manifest, files, _ = read_archive(raw)
    if manifest["device"] != manifest["identity"].get("device"):
        raise ValueError("The backup target and captured identity disagree.")
    edits = json.loads(_bounded(args.edits, 65536)) if args.edits else []
    output, report = prepare(
        files,
        manifest["identity"],
        _bounded(args.application, MAX_FILE),
        edits=edits,
        capacity_bytes=args.file3_capacity,
    )
    report["backup_sha256"] = sha(raw)
    report["requested_edits"] = edits
    report["review_sha256"] = seal(report)
    if args.save_copy is not None:
        if args.review_sha256 != report["review_sha256"]:
            raise ValueError("The reviewed source, settings, capacity or replacement changed.")
        fd = os.open(args.save_copy, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(output)
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
