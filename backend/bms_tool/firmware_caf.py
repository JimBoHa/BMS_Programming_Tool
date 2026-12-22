"""Correlate controller identities in a proposed reload with a pre-upgrade native capture."""

from .caf import MAX_ARCHIVE, CafArchive, Q
from .caf_instance import CafInstanceEditor
from .caf_native_correlation import (
    PROFILE,
    SCOPE,
    CafNativeCorrelationRequest,
    canonical_number,
    compare_archives,
    correlation_identity,
    recorded_identity_agrees,
    string_property,
)
from .native_firmware_review import _read


def _schema(caf, root, pid):
    fields = [x for x in root if x.tag == Q + "property" and x.get("id") == str(pid)]
    raw = caf.scalar(fields[0]) if len(fields) == 1 else None
    if raw and raw["type"] == "unsignedByte" and not raw["attributes"]:
        number = canonical_number(raw["text"], 255)
        if number:
            return number
    raise ValueError("Missing, invalid or ambiguous CAF format.")


def inspect_reload(path, app, evidence, target):
    caf = CafArchive(_read(path, MAX_ARCHIVE))
    root = CafInstanceEditor(caf).root
    versions = {"acs": _schema(caf, root, 4128), "dmcs": _schema(caf, root, 4129)}
    native, identity = correlation_identity(app.data)
    acquired = evidence["identity"]
    request = evidence["request"]
    opts = CafNativeCorrelationRequest(
        capture_id=request["restore_capture_id"],
        snapshot_sha256=request["restore_snapshot_sha256"],
        source_sha256=caf.hash,
    )
    result = compare_archives(
        caf,
        native,
        identity,
        opts,
        profile=PROFILE,
        scope=SCOPE,
        source_field="backup",
        source=request,
        identity_field="recorded_identity",
        identity_agrees=recorded_identity_agrees(acquired["device"], acquired, identity),
    )
    if not result["recorded_identity"] or any(
        row["status"] != "equal" for row in result["device_checks"]
    ):
        raise ValueError("Reload CAF and acquisition must identify the same controller.")
    modules = [r for r in caf.objects.values() if r.get("classid") == "575"]
    version = string_property(caf, modules[0], 3671) if len(modules) == 1 else None
    return {
        "sha256": caf.hash,
        "format_versions": versions,
        "application_database_version": version,
        "format_matches_package": versions == target,
        "identity_classification": result["classification"],
        "coverage": result["coverage"],
        "review_required": versions != target
        or result["classification"] != "recorded-identities-equal",
        "full_program_match_verified": False,
        "compiler_compatibility_verified": False,
    }
