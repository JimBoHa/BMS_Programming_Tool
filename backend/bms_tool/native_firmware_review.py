"""Offline compatibility evidence without connecting, importing or preparing a write."""

from datetime import datetime

from .moi_identity import MoiIdentity, sha
from .native_backup_import import MAX_ARCHIVE, MAX_FILE, read_archive
from .native_snapshot_restore import (
    RestoreSource,
    fresh_current,
    merged,
    reconstruct_source,
    recorded_source,
    records,
)

SCOPE = {
    "profile": "native-firmware-review/1",
    "field_transfer_enabled": False,
    "controller_queries": False,
    "restart_verified": False,
}


def inspect_image(data):
    """Report the actual format. File3 alone cannot identify a firmware build."""
    app = MoiIdentity(data)
    summary = app.summary()
    if app.reader.errors or not all(
        type(v) is int and 0 < v <= 65535 for v in summary["format_versions"].values()
    ):
        raise ValueError("Incomplete native records or application format.")
    return {
        **SCOPE,
        "model": summary["model"],
        "firmware": None,
        "format_versions": summary["format_versions"],
        "native_sha256": sha(app.data),
        "record_count": len(records(app)),
        "saved_parameters_replayed": False,
    }


def _review(raw):
    manifest, files, _ = read_archive(raw)
    request = RestoreSource(
        restore_capture_id=manifest["id"],
        restore_snapshot_sha256=manifest["evidence_sha256"],
    )
    output, evidence = reconstruct_source(manifest, files, request)
    recorded_source(evidence)
    # A second independent merge must be a no-op, including previously absent fields.
    _, app, parameters, replay, _ = merged({**files, 3: output})
    result = inspect_image(output)
    if replay["changed_parameters"] or sha(app.data) != result["native_sha256"]:
        raise ValueError("Saved application settings did not survive replay.")
    identity = evidence["identity"]
    result.update(
        firmware=identity["firmware-revision"],
        application_version=identity["application-software-version"],
        captured_at=evidence["captured_at"],
        source_profile=evidence["profile"],
        archive_sha256=sha(raw),
        saved_parameters_replayed=True,
        saved_application_parameters=replay["matched_parameters"],
        retained_runtime_slots=len(replay["retained_runtime_parameters"]),
    )
    return result, evidence, files, (app, parameters)


def review_archives(raw, after=None):
    """Compare independent captures using existing restore rules, including counters."""
    try:
        result, first, before_files, _ = _review(raw)
        if after is None:
            return result
        later, second, after_files, _ = _review(after)
        if any(first[k] != second[k] for k in ("target", "identity", "profile")):
            raise ValueError("Capture route, identity, firmware or source profile differs.")
        start, end = (datetime.fromisoformat(x["captured_at"]) for x in (first, second))
        if (
            first["request"]["restore_capture_id"] == second["request"]["restore_capture_id"]
            or start.utcoffset() is None
            or end.utcoffset() is None
            or end <= start
        ):
            raise ValueError("Use a different, later capture with a timezone.")
        exact = before_files == after_files
        comparison = {
            "later": later,
            "application_file_match": before_files[3] == after_files[3],
            "all_files_identical": exact,
            "effective_image_match": result["native_sha256"] == later["native_sha256"],
            "settings_match": exact,
        }
        if not exact:
            try:
                old, new = fresh_current(before_files, after_files)
            except ValueError as exc:
                comparison["review_required"] = str(exc)
            else:
                comparison["settings_match"] = True
                comparison["runtime_counters_changed"] = (
                    old["counter_values_sha256"] != new["counter_values_sha256"]
                )
        result["comparison"] = comparison
        return result
    except (KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise ValueError("Incomplete native capture metadata.") from exc


def _read(path, limit):
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if not raw or len(raw) > limit:
        raise ValueError("Empty or oversized native review input.")
    return raw


def review_paths(path, *, after=None, image=False):
    if image:
        if after is not None:
            raise ValueError("Comparison needs two complete native backups.")
        return inspect_image(_read(path, MAX_FILE))
    return review_archives(_read(path, MAX_ARCHIVE), _read(after, MAX_ARCHIVE) if after else None)
