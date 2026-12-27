"""Offline floating-valve drawings for the FX 60/60 controller family."""

import io
import json
import zipfile

from .moi_identity import MoiIdentity, seal, sha
from .moi_parameters import ParameterApplication
from .native_inline_monitor import floating_valve_configuration
from .native_inline_primitives import _templates
from .native_inline_sequence_62 import AlternatingPulseInlineCompiler
from .native_parallel_reheat import _local, zone_floating_60
from .native_parallel_sequence import ZoneStateSequence
from .native_parameter_qualification import inspect_added_types
from .native_reheat_60_pair import verify_pair
from .native_snapshot_restore import records, value_bytes


class _Capture60:
    native_release = 60

    def effective_application(self, files):
        source = ParameterApplication(files[3], files[11], files[12], read_box_flow=True)
        self.saved_parameters = source.parameters
        return source.compile(inspection_only=True)


class Inline60(_Capture60, AlternatingPulseInlineCompiler):
    def body(self):
        points = self.physical
        valve = points["valve"]
        if valve["class_id"] != 251 or floating_valve_configuration(self.application, valve)[
            "terminals"
        ] != [1, 2]:
            raise ValueError(
                "The release-60 inline drawing requires floating heat on OUT1 and OUT2."
            )
        block = self.member(555, name="HTG-O")
        target = self.reader.records[block["ref"]]
        if self.read(target, 3670) != 690:
            raise ValueError("Expected a floating valve driver.")
        _local(self.application, target, 3672, valve)
        super().body()


class Zone60(_Capture60, ZoneStateSequence):
    allow_floating = True

    def physical_sources(self):
        points, self.fan_signals = zone_floating_60(self.application, self.g)
        return points


def draft(files, options, layout):
    """Reopen and check the local candidate before returning it for review."""
    parallel = options.command == "parallel-reheat-draft"
    if (
        options.purpose not in ("observe", "control")
        or layout != "ordered-activities"
        or options.prototype is not None
        or any(
            getattr(options, k, False)
            for k in ("variable_speed", "early_taper", "low_gain", "check_fan_output")
        )
        or getattr(options, "master_instance", None) is not None
        or getattr(options, "zone_state", False) is not parallel
        or getattr(options, "sampling", "alternating-pulses") != "alternating-pulses"
    ):
        raise ValueError(
            "Select built-in ordered Activities and alternating pulses for release 60. "
            "For a parallel box select zone-state with an independent current input."
        )
    source = MoiIdentity(files[3])
    if (
        source.reader.errors
        or source.summary()["model"] != "FX-PCV1630-0"
        or source.summary()["format_versions"] != {"acs": 60, "dmcs": 60}
    ):
        raise ValueError("Expected a complete FX release-60 application.")
    compiler = (Zone60 if parallel else Inline60)(files, _templates(source), options.first_instance)
    qualification = inspect_added_types(compiler.application.source, compiler.merge)
    history = compiler.merge.get("box_flow_results", [])
    if history:
        pairs = [(x["instance"], x["property"]) for x in history]
        if len(set(pairs)) != len(pairs) or any(
            (instance, pid) not in pairs for instance, _ in pairs for pid in (3668, 3669)
        ):
            raise ValueError("A complete pair of historical box test fields is required.")
    compiler.body()
    purpose = options.purpose
    candidate, details = compiler.export(
        shadow=purpose == "observe", grouped=True, position_additions=True, parent_first=True
    )
    details.update(parallel_fan=parallel, controls_outputs=purpose == "control")
    after = MoiIdentity(candidate)
    prior, result = records(compiler.application), records(after)
    if (
        after.reader.errors
        or after.instance != source.instance
        or after.summary()["format_versions"] != source.summary()["format_versions"]
        or after.summary()["model"] != source.summary()["model"]
        or not details["activity_layout"]["flattened_schedule_verified"]
        or details["old_wires_replaced"] != (0 if purpose == "observe" else 1 if parallel else 2)
        or any(
            key not in result or result[key]["sha256"] != row["sha256"]
            for key, row in prior.items()
            if row["class_id"] not in (575, 127)
        )
    ):
        raise ValueError("The release-60 drawing failed preservation checks.")
    for field in compiler.saved_parameters:
        key = field["class"] << 22 | field["instance"]
        pid = field["property"]
        if value_bytes(compiler.application, prior[key], pid) != value_bytes(
            after, result[key], pid
        ):
            raise ValueError("A retained setting differs from the effective source application.")
    report = {
        "profile": "fx-floating-reheat-60/1",
        "fan_mode": "zone-state" if parallel else "inline",
        "purpose": purpose,
        "layout": layout,
        "sampling": "alternating-pulses",
        "inputs_sha256": {str(n): sha(files[n]) for n in (3, 11, 12)},
        "checked_parameter_types": qualification,
        "retained_parameter_count": len(compiler.saved_parameters),
        "historical_box_flow_results": history,
        "history_restoration_verified": False,
        "output_format": "offline-review-zip" if history else "local-moi",
        "compilation": details,
        "controller_queries": False,
        "production_transfer_qualified": False,
        "physical_proof_verified": False,
    }
    if purpose == "control":
        other = (Zone60 if parallel else Inline60)(
            files, _templates(source), options.first_instance
        )
        other.body()
        observed, shadow = other.export(
            shadow=True, grouped=True, position_additions=True, parent_first=True
        )
        if not shadow["shadow"] or shadow["old_wires_replaced"] != 0:
            raise ValueError("Observation drawing changed a control connection.")
        report["connection_review"] = verify_pair(observed, candidate, details, parallel=parallel)
        shadow.update(parallel_fan=parallel, controls_outputs=False)
    else:
        observed, shadow = candidate, details
    report["observation_readback"] = observation_plan(observed, shadow)
    if not history:
        return candidate, report
    return history_bundle(files, options, candidate, report)


def history_bundle(files, options, candidate, report):
    # Never export a standalone drawing if it would omit the saved test slots.
    # Bind the exact parameter files and original program to this review.
    if options.output is not None and options.output.suffix.lower() != ".zip":
        raise ValueError("Save this review as a .zip to retain the historical box test records.")
    members = {f"original/file-{n}.bin": files[n] for n in (3, 11, 12)}
    members["offline/drawing.moi"] = candidate
    report["bundle_members"] = {name: sha(data) for name, data in members.items()}
    members["review.json"] = json.dumps(
        {**report, "review_sha256": seal(report)}, sort_keys=True, allow_nan=False
    ).encode()
    bundle = io.BytesIO()
    with zipfile.ZipFile(bundle, "w") as z:
        for name, data in members.items():
            z.writestr(zipfile.ZipInfo(name), data)
    with zipfile.ZipFile(bundle) as z:
        if z.namelist() != list(members) or any(z.read(k) != v for k, v in members.items()):
            raise ValueError("The draft package did not preserve its application and test history.")
    return bundle.getvalue(), report


def observation_plan(image, graph):
    """Resolve the observation signals from the exported image, without any field reads."""
    from .native_inline_grouped_readback import duration_plan, selection

    if (
        graph["format"] != {"acs": 60, "dmcs": 60}
        or graph["valve_wiring"]["output_type"] != "floating"
        or graph["candidate_sha256"] != sha(image)
        or not graph["shadow"]
        or graph["controls_outputs"]
    ):
        raise ValueError("Expected the reviewed release-60 observation drawing.")
    signals = selection(image, graph)
    timers = duration_plan(
        image, {"compilation": graph, "grouped_request": {"sampling": "alternating-pulses"}}
    )
    return {
        "observation_sha256": sha(image),
        "signals": signals,
        "expected_timers": timers,
        "sampled": False,
    }
