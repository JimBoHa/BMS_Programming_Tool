"""Inspect saved actuator assignments and restore masks without transfer or live reads."""

import math

from .application_store import checked, read_private
from .moi_application import MAX_SOURCE
from .moi_identity import MoiIdentity, sha
from .moi_parameters import ParameterApplication
from .native_io_records import scalar_bytes
from .native_runtime_io import effective_source, retained_cv_identity
from .native_snapshot_restore import records, value_bytes

OUTPUTS = {
    239: ("binary-output", "binary"),
    241: ("analog-output", "analog"),
    251: ("analog-output", "position-adjust"),
}
FIELDS = {
    "name": (2390, "CharacterString"),
    "terminal": (31, "CharacterString"),
    "slot_a": (990, "Unsigned"),
    "slot_b": (991, "Unsigned"),
    "units": (117, "Enumerated"),
    "minimum_output": (652, "Real"),
    "maximum_output": (653, "Real"),
    "stroke_seconds": (3478, "Real"),
}


def _read(app, row, pid, dtype):
    if pid not in row["properties"]:
        return None
    scalar_bytes(app, row, pid, dtype)
    value = app.reader.scalar(row, pid)
    if value is None or (dtype == "Real" and not math.isfinite(value)):
        raise ValueError(f"Invalid native output property {pid}.")
    return value


def _direction(start, end):
    if start is None or end is None:
        return "unknown"
    if start == end:
        return "constant"
    return "decreasing" if end < start else "increasing"


def _settings(app, row, ident):
    cid = ident >> 22
    instance = ident & 4194303
    kind, mode = OUTPUTS[cid] if cid in OUTPUTS else ("analog-value", "value")
    oid = _read(app, row, 75, "ObjectIdentifier")
    if oid != f"{kind},{instance}":
        raise ValueError("The output or restore mask belongs to a different object.")
    settings = {"object": oid, "kind": mode}
    for name, (pid, dtype) in FIELDS.items():
        if name == "name" or cid in OUTPUTS:
            settings[name] = _read(app, row, pid, dtype)
    if cid == 241:
        settings["configured_direction"] = _direction(
            settings["minimum_output"], settings["maximum_output"]
        )
    mask = None
    if 721 in row["properties"]:
        data = value_bytes(app, row, 721)
        if len(data) != 5 or data[:2] != b"\x83\x00" or data[-1] != 0x2F:
            raise ValueError("Expected one restore mask containing exactly 16 priority bits.")
        mask = f"{int.from_bytes(data[2:4], 'big'):016b}"
    settings["restore_bits"] = mask
    return settings


def _capture(manifest, files):
    snapshot = checked(manifest)
    entries = snapshot.get("files")
    identity = snapshot.get("identity")
    if (
        not isinstance(entries, dict)
        or set(entries) != {"3", "11", "12"}
        or not isinstance(identity, dict)
        or identity.get("vendor-identifier") != 5
        or not all(
            isinstance(identity.get(field), str) and identity[field]
            for field in ("object-name", "device", "model-name", "firmware-revision")
        )
    ):
        raise ValueError("Supply the complete manifest from the same backup.")
    for key, data in files.items():
        row = entries[str(key)]
        if (
            not isinstance(row, dict)
            or row.get("sha256") != sha(data)
            or row.get("bytes") != len(data)
        ):
            raise ValueError("The selected files differ from the retained manifest.")
    return identity


def inspect_outputs(files, *, manifest=None):
    """Compare physical records on each side of a local saved-parameter merge."""
    if set(files) not in ({3}, {3, 11, 12}) or (manifest is not None and len(files) != 3):
        raise ValueError("Provide just the drawing or the complete captured file set.")
    if any(
        not isinstance(data, bytes) or not 0 < len(data) <= (MAX_SOURCE if k == 3 else 128 * 1024)
        for k, data in files.items()
    ):
        raise ValueError("Invalid native backup file type or size.")
    identity = _capture(manifest, files) if manifest is not None else None
    original = MoiIdentity(files[3])
    source = original.summary()
    versions = source["format_versions"]
    report = {}
    effective = None
    if (versions["acs"], versions["dmcs"]) in ((60, 60), (62, 62)):
        if len(files) == 3:
            merge = ParameterApplication(files[3], files[11], files[12], read_box_flow=True)
            output, report = merge.compile(inspection_only=True)
            effective = MoiIdentity(output)
    elif identity and retained_cv_identity(source, identity):
        effective, proof = effective_source(files, identity, retained_copy=True)
        report = proof["saved_parameter_merge"]
    else:
        raise ValueError("Unsupported native output source or missing retained CV identity.")
    actual = effective if effective is not None else original
    summary = actual.summary()
    if original.reader.errors or actual.reader.errors or summary["format_versions"] != versions:
        raise ValueError("The native drawing or saved format is inconsistent.")
    if identity and (
        identity["device"] != f"device,{actual.instance}"
        or identity["object-name"] != summary["name"]
        or identity["model-name"] != summary["model"]
    ):
        raise ValueError("The saved output source differs from the capture identity.")

    before, after = records(original), records(actual)
    outputs, values = [], []
    for ident in sorted(before.keys() | after.keys()):
        cid = ident >> 22
        if cid not in (*OUTPUTS, 526):
            continue
        if ident not in before or ident not in after:
            raise ValueError("Saved parameter reconstruction changed output membership.")
        if cid == 526 and 721 not in after[ident]["properties"]:
            continue
        raw = _settings(original, before[ident], ident)
        saved = _settings(actual, after[ident], ident) if effective is not None else None
        row = {
            "drawing": raw,
            "saved": saved,
            "changed_fields": [key for key in raw if raw[key] != saved[key]] if saved else None,
        }
        (values if cid == 526 else outputs).append(row)
    return {
        "profile": "native-output-inspection/1",
        "source": "drawing-only" if effective is None else "drawing-and-saved-parameters",
        "inputs_sha256": {str(key): sha(value) for key, value in files.items()},
        "manifest_sha256": sha(manifest) if manifest is not None else None,
        "device": f"device,{actual.instance}",
        "model": summary["model"],
        "format_versions": versions,
        "outputs": outputs,
        "analog_value_masks": values,
        "historical_box_flow_fields": len(report.get("box_flow_results", [])),
        "controller_queries": False,
        "controller_writes": False,
        "production_transfer_qualified": False,
        "notes": [
            "Direction compares configured output endpoints. Verify installed actuator travel separately.",
            "Null fields are absent. Restore bits retain their stored order and do not report active commands.",
            "Local files cannot prove live wiring, airflow or valve position.",
        ],
    }


def inspect_local_outputs(options):
    paths = {3: options.application}
    if options.drawing_only:
        if options.static or options.dynamic or options.manifest:
            raise ValueError("Drawing-only inspection cannot omit selected saved files.")
    else:
        if not options.static or not options.dynamic:
            raise ValueError("Supply both saved files or explicitly select --drawing-only.")
        paths.update({11: options.static, 12: options.dynamic})
    inputs = list(paths.values()) + ([options.manifest] if options.manifest else [])
    if len({p.resolve() for p in inputs}) != len(inputs):
        raise ValueError("Select distinct output inspection files.")
    files = {k: read_private(p, MAX_SOURCE if k == 3 else 128 * 1024) for k, p in paths.items()}
    manifest = read_private(options.manifest, 128 * 1024) if options.manifest else None
    return inspect_outputs(files, manifest=manifest)
