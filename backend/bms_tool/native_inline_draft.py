"""Review and save a local engineering copy built from a complete inline controller capture."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

from pydantic import Field, StrictBool, model_validator

from . import native_inline_primitives as primitives
from .file_access import sync_directory
from .moi_application import MAX_SOURCE
from .moi_identity import MoiIdentity, seal, sha
from .native_discharge_response import STANDARD, choice, selected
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
    return valve_class(snapshot, image) is not None


def valve_class(snapshot, image):
    identity = snapshot.get("identity") or {}
    if not snapshot.get("source_identity_matches") or identity.get("model-name") not in MODELS:
        return None
    try:
        app = MoiIdentity(image)
        roots = [r for r in app.records if r["class_id"] == 575]
        if len(roots) != 1 or app.summary()["format_versions"] != {"acs": 62, "dmcs": 62}:
            return None
        root = app.reader.scalar(roots[0], 32527)
        physical = sources(
            app, app.reader.diagram(root, retained_activity_refs=True), allow_floating=True
        )
        return physical["valve"]["class_id"]
    except (KeyError, TypeError, ValueError):
        return None


def _bounded(path, limit):
    with path.open("rb") as stream:
        content = stream.read(limit + 1)
    if not 0 < len(content) <= limit:
        raise ValueError("A native source file is empty or exceeds its size bound.")
    return content


def require_grouped_response(built_in, layout, sampling):
    if (
        not built_in
        or layout != "ordered-activities"
        or sampling not in ("completed-second", "guarded-second", "alternating-pulses")
    ):
        raise ValueError(
            "Early taper requires built-in ordered Activities with completed seconds, "
            "guarded seconds or alternating pulses."
        )


def compile_draft(
    files,
    prototype,
    first_instance,
    purpose,
    layout,
    sampling="paired",
    *,
    early_taper=False,
    low_gain=False,
):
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
    response = choice(early_taper, low_gain)
    if response != STANDARD:
        require_grouped_response(built_in, layout, sampling)
    if built_in:
        prototype = primitives.catalogue(files[3])
    compiler = compilers[sampling](files, prototype, first_instance)
    if response != STANDARD:
        if compiler.floating_valve is not None:
            raise ValueError("Early taper requires a proportional heating output.")
        compiler.response = response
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


def _parallel_draft(
    files,
    first,
    purpose,
    early,
    comparison_key,
    *,
    low_gain=False,
    variable_speed=False,
    zone_state=False,
    master_instance=None,
    check_fan_output=False,
):
    from .native_parallel_sequence import compare_pair, compile_parallel

    choice(early, low_gain)
    tuning = {"early_taper": True} if early else {"low_gain": True} if low_gain else {}
    if check_fan_output is not False:
        tuning["check_fan_output"] = check_fan_output
    if variable_speed is not False:
        tuning["variable_speed"] = variable_speed
    if zone_state is not False:
        tuning["zone_state"] = zone_state
    if master_instance is not None:
        tuning["master_instance"] = master_instance
    image, report = compile_parallel(files, first, purpose=purpose, **tuning)
    if purpose == "control":
        observed, _ = compile_parallel(files, first, purpose="observe", **tuning)
        report[comparison_key] = compare_pair(files, observed, image, **tuning)
    return image, report


def reviewed_draft(files, options, purpose, *, prototype=None):
    if getattr(options, "heat_proof", None) is not None:
        from .native_heat_proof import reviewed

        if prototype is not None:
            raise ValueError("The selected interlock uses built-in blocks.")
        return reviewed(files, options, purpose)
    early = getattr(options, "early_taper", False)
    if not getattr(options, "parallel_fan", False):
        return compile_draft(
            files,
            prototype,
            options.first_instance,
            purpose,
            getattr(options, "layout", "ordered-activities"),
            options.sampling,
            early_taper=early,
            low_gain=getattr(options, "low_gain", False),
        )
    if prototype is not None or options.sampling != "alternating-pulses":
        raise ValueError("The parallel fan drawing requires built-in alternating pulses.")
    image, info = _parallel_draft(
        files,
        options.first_instance,
        purpose,
        early,
        "comparison",
        low_gain=getattr(options, "low_gain", False),
    )
    return image, {
        **info,
        "parallel_fan": True,
        "sampling": options.sampling,
        "layout": "ordered-activities",
    }


class RetainedDraft(MonitorReview):
    heat_proof: Literal["fan-status", "fan-command", "inline-flow", "inline-unused-fan"] | None = (
        Field(default=None, exclude_if=lambda v: v is None)
    )
    zone_state: StrictBool = Field(default=False, exclude_if=lambda v: not v)
    early_taper: StrictBool = False
    low_gain: StrictBool = False
    parallel_fan: StrictBool = False
    check_fan_output: StrictBool = False
    parallel_archive_sha256: Hash | None = None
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
        from .native_heat_proof import validate_selection

        validate_selection(self)
        has_capture = self.prototype_source == "capture"
        if self.check_fan_output and self.parallel_archive_sha256 is None:
            raise ValueError("Checking the effective fan output needs a verified parallel archive.")
        if self.parallel_archive_sha256 is not None and not self.parallel_fan:
            raise ValueError("Select the parallel fan drawing from this archive.")
        if self.parallel_fan and (
            has_capture
            or self.sampling != "alternating-pulses"
            or self.layout != "ordered-activities"
        ):
            raise ValueError("Select built-in, ordered alternating pulses for a parallel fan.")
        if selected(self) != STANDARD:
            require_grouped_response(not has_capture, self.layout, self.sampling)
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


def _archive_copy(source, files, options):
    # Local copies may use additional fan profiles. Leave grouped installation
    # and its previously sealed relay comparisons on their original path.
    from .native_parallel_archive import verified_selection

    archive = verified_selection(source, files, options.parallel_archive_sha256)
    mode = archive["fan_mode"]
    candidate, report = _parallel_draft(
        files,
        options.first_instance,
        options.purpose,
        options.early_taper,
        "comparison",
        low_gain=options.low_gain,
        variable_speed=mode == "variable-speed",
        zone_state=mode == "zone-state",
        master_instance=archive["master_instance"],
        check_fan_output=options.check_fan_output,
    )
    info = report["compilation"]
    if (
        report["profile"] != archive["draft_profile"]
        or report["inputs_sha256"] != archive["inputs_sha256"]
        or report.get("master_bindings", {}) != archive["master_bindings"]
        or info["effective_native_sha256"] != archive["effective_sha256"]
        or any(info["points"][k] != v["object"] for k, v in archive["points"].items())
    ):
        raise ValueError("The local drawing differs from the verified fan and valve sources.")
    return candidate, {
        **report,
        "parallel_fan": True,
        "parallel_archive": archive,
        "sampling": options.sampling,
        "layout": options.layout,
    }


def _supported_source(identity, files, options):
    from .native_reheat_60_pilot import retained

    return retained(identity, files, options) or primitives.supports(identity)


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
    elif not _supported_source(identity, files, options):
        raise ValueError(
            "Built-in logic blocks are unavailable for this captured model or firmware."
        )
    _, recovery = native.restore_source(
        {"restore_capture_id": source["id"], "restore_snapshot_sha256": source["evidence_sha256"]}
    )
    require_restore_source(recovery)
    if getattr(options, "parallel_archive_sha256", None) is not None:
        candidate, compiled = _archive_copy(source, files, options)
    else:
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


def _local_files(options):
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
    return {
        n: _bounded(path, size)
        for n, path, size in zip(
            (3, 11, 12), paths, (MAX_SOURCE, 128 * 1024, 128 * 1024), strict=True
        )
    }


def inspect_parallel_inputs(options):
    from .native_parallel_inputs import inspect_inputs

    return inspect_inputs(
        _local_files(options),
        variable_speed=options.variable_speed,
        zone_state=options.zone_state,
        master_instance=options.master_instance,
    )


def local_draft(options):
    files = _local_files(options)
    prototype = _bounded(options.prototype, MAX_SOURCE) if options.prototype else None

    release_60 = MoiIdentity(files[3]).summary()["format_versions"] == {"acs": 60, "dmcs": 60}

    def compile_layout(layout):
        if getattr(options, "heat_proof", None) is not None:
            from .native_heat_proof import local_review

            return local_review(files, options, layout, prototype)
        if release_60:
            from .native_reheat_60 import draft

            return draft(files, options, layout)
        early = getattr(options, "early_taper", False)
        if getattr(options, "command", None) == "parallel-reheat-draft":
            if prototype is not None or layout != "ordered-activities":
                raise ValueError(
                    "The parallel profile uses built-in blocks and ordered Activities."
                )
            return _parallel_draft(
                files,
                options.first_instance,
                options.purpose,
                early,
                "valve_connection",
                low_gain=getattr(options, "low_gain", False),
                variable_speed=getattr(options, "variable_speed", False),
                zone_state=getattr(options, "zone_state", False),
                master_instance=getattr(options, "master_instance", None),
                check_fan_output=getattr(options, "check_fan_output", False),
            )
        return compile_draft(
            files,
            prototype,
            options.first_instance,
            options.purpose,
            layout,
            getattr(options, "sampling", "paired"),
            early_taper=early,
            low_gain=getattr(options, "low_gain", False),
        )

    candidate, review = compile_layout(options.layout or "ordered-activities")
    fingerprint = seal(review)
    if options.output is not None:
        if (
            not release_60
            and getattr(options, "heat_proof", None) is None
            and options.layout is None
            and options.review_sha256 != fingerprint
            and selected(options) == STANDARD
        ):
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
