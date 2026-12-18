"""Rehearse a whole native CV application and its local I/O edits against a backup."""

import argparse
import json
import os
from pathlib import Path

from bacpypes3.pdu import PDUData
from bacpypes3.primitivedata import TagClass, TagList

from .moi_identity import MoiIdentity, seal, sha
from .moi_parameters import ParameterApplication
from .native_backup_import import MAX_ARCHIVE, MAX_FILE, read_archive
from .native_contact_points import contact_bindings, reviewed_network_inputs
from .native_cv_sensor_profile import retain
from .native_inputs import archive, raw_property
from .native_io_records import scalar_bytes
from .native_output_points import bindings
from .native_parameter_qualification import qualify_parameter_additions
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
    for prefix, by_slot in (
        ("IN", contact_bindings(app, capacity, replacement_review=True)),
        ("OUT", bindings(app)),
    ):
        for slot, row in sorted(by_slot.items()):
            result[f"{prefix}{slot}"] = {
                "object": app.reader.scalar(row, 75),
                "name": app.reader.scalar(row, 2390),
                "type": row["class_id"],
                "label": app.reader.scalar(row, 31),
            }
    return result


def _point_changes(current, proposed):
    """List changed named points by BACnet ID, without inferring name aliases."""

    def points(app):
        result = {}
        for row in app.records:
            public = app.reader.scalar(row, 75)
            if not isinstance(public, str) or public.split(",")[0] not in (
                "analog-input",
                "analog-output",
                "analog-value",
                "binary-input",
                "binary-output",
                "binary-value",
                "multi-state-input",
                "multi-state-output",
                "multi-state-value",
            ):
                continue
            result[public] = {
                "name": app.reader.scalar(row, 2390),
                "reference": app.reader.scalar(row, 32527),
                "class": row["class_id"],
                "units": app.reader.scalar(row, 117),
            }
        return result

    old, new = points(current), points(proposed)
    return [
        {"object": key, "before": old.get(key), "after": new.get(key)}
        for key in sorted(old.keys() | new.keys())
        if old.get(key) != new.get(key)
        and (old.get(key, {}).get("name") or new.get(key, {}).get("name"))
    ]


def _sensor_channels(app, row, owners):
    """Describe a previously validated SA map without guessing an unfamiliar source."""
    if row["class_id"] != 910:
        return None
    raw = raw_property(app, row, 1248)
    tags = list(TagList.decode(PDUData(raw[:-1])))
    channels = []
    depth = 0
    for pos, tag in enumerate(tags):
        if tag.tag_class == TagClass.closing:
            depth -= 1
        if tag.tag_class != TagClass.opening:
            continue
        depth += 1
        if depth != 1:
            continue
        # local_io_host already required exactly one native owner per destination.
        local = str(tags[pos + 1].app_to_object())
        owner = owners[local]
        remote = None
        if pos + 3 < len(tags):
            group, source = tags[pos + 2 : pos + 4]
            if (
                group.tag_class == TagClass.opening
                and group.tag_number == 4
                and source.tag_class == TagClass.application
                and source.tag_number == 12
                and len(source.tag_data) == 4
            ):
                remote = str(source.app_to_object())
        channels.append(
            {
                "local": local,
                "remote": remote,
                "name": app.reader.scalar(owner, 2390),
                "description": app.reader.scalar(owner, 28),
                "minimum": app.reader.scalar(owner, 69),
                "maximum": app.reader.scalar(owner, 65),
                "units": app.reader.scalar(owner, 117),
                "relinquish_default": app.reader.scalar(owner, 104),
            }
        )
    return channels


def _sensor_inventory(app):
    owners = {app.reader.scalar(row, 75): row for row in app.records}
    return [
        {
            "class": row["class_id"],
            "object": app.reader.scalar(row, 75),
            "reference": app.reader.scalar(row, 32527),
            "name": app.reader.scalar(row, 2390),
            "address": app.reader.scalar(row, 2858),
            "mappings": _sensor_channels(app, row, owners),
        }
        for row in app.records
        if row["class_id"] in (627, 910)
    ]


def _saved_coverage(current, proposed, files):
    """Replay checks only matched selectors. Account for those that disappeared too."""

    def matched(app):
        directory = ParameterApplication(app.source, files[11], files[12])
        index = records(app)
        return {
            (p["class"], p["instance"], p["property"]): index[p["class"] << 22 | p["instance"]]
            for p in directory.parameters
        }

    def details(app, row, key):
        cid, instance, pid = key
        return {
            "class": cid,
            "instance": instance,
            "property": pid,
            "name": app.reader.scalar(row, 2390),
            "object": app.reader.scalar(row, 75),
            "reference": app.reader.scalar(row, 32527),
        }

    old, new = matched(current), matched(proposed)
    changed = []
    for key in sorted(old.keys() & new.keys()):
        before = details(current, old[key], key)
        after = details(proposed, new[key], key)
        same_value = raw_property(current, old[key], key[2]) == raw_property(
            proposed, new[key], key[2]
        )
        if before != after or not same_value:
            changed.append({"before": before, "after": after, "same_value": same_value})
    return {
        "original_count": len(old),
        "replacement_count": len(new),
        "unchanged_count": len(old.keys() & new.keys()) - len(changed),
        "changed": changed,
        "unmatched": [details(current, old[key], key) for key in sorted(old.keys() - new.keys())],
        "replacement_only": [
            details(proposed, new[key], key) for key in sorted(new.keys() - old.keys())
        ],
    }


def _assigned(candidate, original, identity):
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
    return a


def _complete_missing(candidate, current, files, identity):
    """Copy only omitted, independently typed fields with the same saved owner."""
    draft = _assigned(candidate, current, identity)
    rebuilt, merge = ParameterApplication(candidate, files[11], files[12]).compile()
    changes = merge["changed_parameters"]
    if not changes:
        return candidate, []
    if any(not field.get("added") for field in changes):
        raise ValueError("An explicit program setting conflicts with the saved parameters.")
    if len(rebuilt) > MAX_FILE:
        raise ValueError("Completed program exceeds the File 3 size bound.")
    qualify_parameter_additions(rebuilt, merge)
    completed = MoiIdentity(rebuilt)
    prior, proposed, finished = records(current), records(draft), records(completed)
    if list(proposed) != list(finished):
        raise ValueError("Completing settings changed the program record order.")
    saved = ParameterApplication(current.source, files[11], files[12])
    selectors = {(p["class"], p["instance"], p["property"]) for p in saved.parameters}
    fields = []
    for item in changes:
        cid, instance, pid = item["class"], item["instance"], item["property"]
        oid = cid << 22 | instance
        if (cid, instance, pid) not in selectors or oid not in prior:
            raise ValueError("An omitted field has no original saved owner.")
        before, after = prior[oid], proposed[oid]
        for prop, kind in ((75, "ObjectIdentifier"), (32527, "CharacterString")):
            scalar_bytes(current, before, prop, kind)
            scalar_bytes(draft, after, prop, kind)
        # Reject reuse of the selector by a different name, reference, unit,
        # physical terminal or network mapping. The sensor setup Boolean
        # can itself be the omitted field. Check it on the completed
        # object below, and require every other binding on the draft.
        if any(
            raw_property(current, before, p) != raw_property(draft, after, p)
            for p in (75, 32527, 2390, 31, 117, 518, 519, 990, 991, 1248, 2577, 2858, 3645)
            if (cid, pid, p) != (910, 518, 518)
        ):
            raise ValueError("The saved field owner or its terminal configuration changed.")
        if pid in after["properties"] or raw_property(current, before, pid) != raw_property(
            completed, finished[oid], pid
        ):
            raise ValueError("The recovered property differs from the original effective field.")
        fields.append({"class": cid, "instance": instance, "property": pid})
    return rebuilt, fields


def _check(candidate, original, files, identity):
    a = _assigned(candidate, original, identity)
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


def prepare(
    files,
    identity,
    program,
    *,
    edits=(),
    capacity_bytes=None,
    fill_omitted=False,
    retain_sensor_profile=False,
):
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
    if type(fill_omitted) is not bool:
        raise ValueError("Use a boolean for filling omitted parameters.")
    output, filled = (
        _complete_missing(program, current, files, identity) if fill_omitted else (program, [])
    )
    a, hw, sensors, proposed = _check(output, current, files, identity)
    if type(retain_sensor_profile) is not bool:
        raise ValueError("Use a boolean for sensor profile retention.")
    retained = None
    if retain_sensor_profile:
        output, retained = retain(current, a)
        if len(output) > MAX_FILE:
            raise ValueError("Sensor profile exceeds the File 3 size bound.")
        a, hw, sensors, proposed = _check(output, current, files, identity)
    changes = []
    for request in edits:
        edit = RuntimeIOEdit.model_validate(request)
        result, report = _edit_copy(files, a, {}, hw, sensors, edit, replacement_review=True)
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
        "point_changes": _point_changes(current, a),
        "terminals": proposed,
        "network_inputs": {
            "before": reviewed_network_inputs(current),
            "after": reviewed_network_inputs(a),
        },
        "network_sensors": {"before": _sensor_inventory(current), "after": _sensor_inventory(a)},
        "fill_omitted": fill_omitted,
        "filled_parameters": filled,
        "saved_parameters": _saved_coverage(current, a, files),
        "saved_parameter_replay_verified": True,
        "copy_bytes": len(output),
        "active_file3_capacity_bytes": capacity_bytes,
        "fits_active_file3": None if capacity_bytes is None else len(output) <= capacity_bytes,
        "controller_writes": False,
        "activation_verified": False,
        "logic_verified": False,
    }
    if retained is not None:
        same, verification = retain(current, a)
        if same != output or verification["changed"]:
            raise ValueError("The final copy failed sensor profile verification.")
        report["retained_sensor_profile"] = retained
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
    parser.add_argument(
        "--fill-omitted",
        action="store_true",
        help="Include matching omitted settings from the original backup in the reviewed copy.",
    )
    parser.add_argument(
        "--retain-sensor-profile",
        action="store_true",
        help="Retain the original class 910 registration for a compatible SA mapping in this copy.",
    )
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
        fill_omitted=args.fill_omitted,
        retain_sensor_profile=args.retain_sensor_profile,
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
