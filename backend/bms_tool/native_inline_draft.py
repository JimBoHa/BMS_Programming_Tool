"""Review and save a local engineering copy built from a complete inline controller capture."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

from pydantic import StrictBool, model_validator

from . import native_inline_primitives as primitives
from .file_access import sync_directory
from .moi_application import MAX_SOURCE
from .moi_identity import MoiIdentity, seal, sha
from .native_inline_monitor import MODELS, sources
from .native_inline_monitor_transfer import MonitorReview
from .native_inline_sequence_62 import (
    AlternatingPulseInlineCompiler,
    CompletedSecondInlineCompiler,
    EdgeTimedInlineSequenceCompiler,
    GuardedSecondInlineCompiler,
    LegacyInlineSequenceCompiler,
)
from .native_parameter_qualification import qualify_parameter_additions
from .native_snapshot_restore import Hash, Identifier, require_restore_source

PROFILE = "native-inline-local-program-draft/1"


def offered(snapshot, image):
    identity = snapshot.get("identity") or {}
    if not snapshot.get("source_identity_matches") or identity.get("model-name") not in MODELS:
        return False
    try:
        app = MoiIdentity(image)
        roots = [r for r in app.records if r["class_id"] == 575]
        if len(roots) != 1 or app.summary()["format_versions"] != {"acs": 62, "dmcs": 62}:
            return False
        root = app.reader.scalar(roots[0], 32527)
        sources(app, app.reader.diagram(root, retained_activity_refs=True), allow_floating=True)
    except (KeyError, TypeError, ValueError):
        return False
    return True


def _bounded(path, limit):
    with path.open("rb") as stream:
        content = stream.read(limit + 1)
    if not 0 < len(content) <= limit:
        raise ValueError("A native source file is empty or exceeds its size bound.")
    return content


def compile_draft(files, prototype, first_instance, purpose, layout, sampling="paired"):
    if purpose not in ("observe", "control") or layout not in (
        "activities",
        "positioned-activities",
        "ordered-activities",
        "flat",
    ):
        raise ValueError("Unknown inline reheat draft purpose or layout.")
    compilers = {
        "paired": LegacyInlineSequenceCompiler,
        "clock-edge": EdgeTimedInlineSequenceCompiler,
        "completed-second": CompletedSecondInlineCompiler,
        "guarded-second": GuardedSecondInlineCompiler,
        "alternating-pulses": AlternatingPulseInlineCompiler,
    }
    if sampling not in compilers:
        raise ValueError("Unknown inline sampling method.")
    built_in = prototype is None
    if built_in:
        prototype = primitives.catalogue(files[3])
    compiler = compilers[sampling](files, prototype, first_instance)
    qualification = qualify_parameter_additions(compiler.application.source, compiler.merge)
    compiler.body()
    candidate, details = compiler.export(
        shadow=purpose == "observe",
        grouped=layout != "flat",
        position_additions=layout in ("positioned-activities", "ordered-activities"),
        parent_first=layout == "ordered-activities",
    )
    review = {
        "profile": PROFILE,
        "inputs_sha256": {str(n): sha(data) for n, data in files.items()},
        "prototype_sha256": sha(prototype),
        "purpose": purpose,
        "layout": layout,
        "parameter_qualification": qualification,
        "compilation": details,
        "controller_queries": False,
        "production_transfer_qualified": False,
    }
    # Preserve the exact bytes and review digest for existing paired-clock drafts.
    if sampling != "paired":
        review["sampling"] = sampling
    if built_in:
        review["primitive_catalogue"] = primitives.VERSION
    return candidate, review


def reviewed_draft(files, options, purpose, *, prototype=None):
    if not getattr(options, "parallel_fan", False):
        return compile_draft(
            files,
            prototype,
            options.first_instance,
            purpose,
            getattr(options, "layout", "ordered-activities"),
            options.sampling,
        )
    from .native_parallel_sequence import compare_pair, compile_parallel

    if prototype is not None or options.sampling != "alternating-pulses":
        raise ValueError("The parallel fan drawing requires built-in alternating pulses.")
    image, info = compile_parallel(files, options.first_instance, purpose=purpose)
    if purpose == "control":
        observation, _ = compile_parallel(files, options.first_instance, purpose="observe")
        info["comparison"] = compare_pair(files, observation, image)
    return image, {
        **info,
        "parallel_fan": True,
        "sampling": options.sampling,
        "layout": "ordered-activities",
    }


class RetainedDraft(MonitorReview):
    parallel_fan: StrictBool = False
    prototype_source: Literal["capture", "built-in"] = "capture"
    prototype_capture_id: Identifier | None = None
    prototype_sha256: Hash | None = None
    purpose: Literal["observe", "control"] = "observe"
    layout: Literal["activities", "positioned-activities", "ordered-activities", "flat"] = (
        "activities"
    )
    sampling: Literal[
        "paired", "clock-edge", "completed-second", "guarded-second", "alternating-pulses"
    ] = "paired"
    include_identifier_counts: StrictBool = False

    @model_validator(mode="after")
    def source_fields(self):
        has_capture = self.prototype_source == "capture"
        if self.parallel_fan and (
            has_capture
            or self.sampling != "alternating-pulses"
            or self.layout != "ordered-activities"
        ):
            raise ValueError("Select built-in, ordered alternating pulses for a parallel fan.")
        if any(
            (value is not None) != has_capture
            for value in (self.prototype_capture_id, self.prototype_sha256)
        ):
            raise ValueError(
                "Select built-in blocks or specify both fields of a verified source capture."
            )
        return self


class RetainedExport(RetainedDraft):
    review_sha256: Hash


def declared_identifiers(image):
    """Count explicit Object Identifiers across all native records, including metadata."""
    app = MoiIdentity(image)
    values = []
    for record in app.records:
        scalar = record["properties"].get(75, {}).get("scalar")
        if scalar and scalar["datatype"] == "ObjectIdentifier":
            values.append(scalar["value"])
    unique = set(values)
    return unique, {
        "distinct": len(unique),
        "additional_declarations": len(values) - len(unique),
        "records_without_typed_identifier": len(app.records) - len(values),
    }


def compare_identifiers(source, candidate):
    original, before = declared_identifiers(source)
    proposed, after = declared_identifiers(candidate)
    return {
        "original": before,
        "proposed": after,
        "added": len(proposed - original),
        "removed": len(original - proposed),
    }


def from_captures(native, options):
    source, files = native.storage.load(options.capture_id)
    if (
        source["target"] != native.target(options)
        or source["device"] != options.device
        or source["evidence_sha256"] != options.snapshot_sha256
        or not source.get("source_identity_matches")
    ):
        raise ValueError("Select the exact target and verified captures for the inline draft.")
    identity = source["identity"]
    prototype = None
    origin = {}
    if options.prototype_source == "capture":
        donor, library = native.storage.load(options.prototype_capture_id)
        if (
            not donor.get("source_identity_matches")
            or donor["evidence_sha256"] != options.prototype_sha256
        ):
            raise ValueError("Select the exact target and verified captures for the inline draft.")
        if any(
            identity.get(key) in (None, "") or identity.get(key) != donor["identity"].get(key)
            for key in ("model-name", "firmware-revision", "vendor-identifier")
        ):
            raise ValueError("The primitive source must have the same model, firmware and vendor.")
        prototype = library[3]
        origin = {
            "prototype_capture_id": donor["id"],
            "prototype_snapshot_sha256": donor["evidence_sha256"],
        }
    elif not primitives.supports(identity):
        raise ValueError(
            "Built-in logic blocks are unavailable for this captured model or firmware."
        )
    _, recovery = native.restore_source(
        {"restore_capture_id": source["id"], "restore_snapshot_sha256": source["evidence_sha256"]}
    )
    require_restore_source(recovery)
    candidate, compiled = reviewed_draft(files, options, options.purpose, prototype=prototype)
    report = {
        **compiled,
        "target": {**source["target"], "device": source["device"]},
        "identity": identity,
        "capture_id": source["id"],
        "snapshot_sha256": source["evidence_sha256"],
        **origin,
    }
    if options.include_identifier_counts:
        report["identifier_counts"] = compare_identifiers(files[3], candidate)
    digest = seal(report)
    if isinstance(options, RetainedExport) and digest != options.review_sha256:
        raise ValueError("The source, settings or layout differ from the reviewed local draft.")
    return candidate, {**report, "review_sha256": digest}


def local_draft(options):
    paths = (options.application, options.static, options.dynamic)
    if len({path.resolve() for path in paths}) != 3 or (
        options.prototype
        and options.prototype.resolve()
        in {
            options.static.resolve(),
            options.dynamic.resolve(),
        }
    ):
        raise ValueError("Supply distinct application and saved-parameter files.")
    files = {
        n: _bounded(path, size)
        for n, path, size in zip(
            (3, 11, 12), paths, (MAX_SOURCE, 128 * 1024, 128 * 1024), strict=True
        )
    }
    prototype = _bounded(options.prototype, MAX_SOURCE) if options.prototype else None

    def compile_layout(layout):
        if getattr(options, "command", None) == "parallel-reheat-draft":
            from .native_parallel_sequence import compare_pair, compile_parallel

            if prototype is not None or layout != "ordered-activities":
                raise ValueError(
                    "The parallel profile uses built-in blocks and ordered Activities."
                )
            image, report = compile_parallel(files, options.first_instance, purpose=options.purpose)
            if options.purpose == "control":
                observed, _ = compile_parallel(files, options.first_instance, purpose="observe")
                report["valve_connection"] = compare_pair(files, observed, image)
            return image, report
        return compile_draft(
            files,
            prototype,
            options.first_instance,
            options.purpose,
            layout,
            getattr(options, "sampling", "paired"),
        )

    candidate, review = compile_layout(options.layout or "ordered-activities")
    fingerprint = seal(review)
    if options.output is not None:
        if options.layout is None and options.review_sha256 != fingerprint:
            # Older CLI reviews omitted the layout when they sealed an "activities" export.
            candidate, review = compile_layout("activities")
            fingerprint = seal(review)
        if options.review_sha256 != fingerprint:
            raise ValueError("Review the current files, layout and valve wiring before saving.")
        writer = NamedTemporaryFile(
            dir=options.output.parent, prefix=".inline-draft-", delete=False
        )
        try:
            with writer:
                writer.write(candidate)
                writer.flush()
                os.fsync(writer.fileno())
            os.link(writer.name, options.output)
            sync_directory(options.output.parent)
        finally:
            Path(writer.name).unlink(missing_ok=True)
    return {
        **review,
        "review_sha256": fingerprint,
        "local_copy_written": options.output is not None,
    }
