"""Select one explicit coil interlock and verify its local program pair."""

from .moi_identity import MoiIdentity, sha
from .native_discharge_response import choice
from .native_effective_fan import verify_output_reader
from .native_inline_primitives import _templates, catalogue
from .native_inline_sequence_62 import AlternatingPulseInlineCompiler
from .native_parallel_reheat import zone_coil
from .native_parallel_sequence import ParallelSequence, ZoneStateSequence
from .native_parameter_qualification import inspect_added_types
from .native_reheat_60 import Inline60, _Capture60
from .native_snapshot_restore import records, value_bytes


class InlineWithFanObjects(ParallelSequence):
    """Single duct coil with the original controller's unused fan objects.

    Verify and retain the entire fan layout. Only the valve wire changes.
    The fan points cannot participate in the new heat permission.
    """

    def coil_airflow(self, primary, ready):
        return primary


class _Zone(ZoneStateSequence):
    allow_floating = True

    def physical_sources(self):
        points, self.fan_signals = zone_coil(
            self.application, self.g, release=self.native_release, heat_proof=self.heat_proof
        )
        return points


class _Zone60(_Capture60, _Zone):
    pass


def _compile(files, first, mode, zone, low_gain, shadow):
    source = MoiIdentity(files[3])
    fmt = source.summary()["format_versions"]
    version = fmt.get("acs")
    if (
        source.reader.errors
        or version not in (60, 62)
        or fmt != {"acs": version, "dmcs": version}
        or type(zone) is not bool
        or type(low_gain) is not bool
    ):
        raise ValueError("Choose one supported release and fan profile.")
    if mode == "inline-flow" and not zone:
        family = Inline60 if version == 60 else AlternatingPulseInlineCompiler
    elif zone and mode in ("fan-status", "fan-command"):
        family = _Zone60 if version == 60 else _Zone
    elif (
        not zone
        and mode == "inline-unused-fan"
        and version == 62
        and source.summary()["model"] == "MS-VMA1630-0"
    ):
        family = InlineWithFanObjects
    elif not zone and mode == "fan-status" and version == 62:
        family = ParallelSequence
    else:
        raise ValueError("The heat proof does not match the selected application.")

    class Drawing(family):
        heat_proof = mode
        native_release = version

    if version == 60 and source.summary()["model"] != "FX-PCV1630-0":
        raise ValueError("Expected an FX release-60 terminal.")
    compiler = Drawing(files, _templates(source) if version == 60 else catalogue(files[3]), first)
    if low_gain and compiler.floating_valve is not None:
        raise ValueError("Select a proportional valve for the low gain response.")
    compiler.response = choice(False, low_gain)
    types = inspect_added_types(compiler.application.source, compiler.merge)
    history = compiler.merge.get("box_flow_results", [])
    if history:
        fields = [(item["instance"], item["property"]) for item in history]
        if len(fields) != len(set(fields)) or any(
            (i, p) not in fields for i, _ in fields for p in (3668, 3669)
        ):
            raise ValueError("A complete pair of historical box test fields is required.")
    compiler.body()
    image, graph = compiler.export(
        shadow=shadow, grouped=True, position_additions=True, parent_first=True
    )
    candidate = MoiIdentity(image)
    before, after = records(compiler.application), records(candidate)
    if (
        candidate.reader.errors
        or candidate.summary()["format_versions"] != fmt
        or candidate.instance != source.instance
        or candidate.summary()["model"] != source.summary()["model"]
        or graph["old_wires_replaced"] != (0 if shadow else 2 if mode == "inline-flow" else 1)
        or not graph["activity_layout"]["flattened_schedule_verified"]
        or graph["candidate_sha256"] != sha(image)
        or any(
            k not in after or after[k]["sha256"] != r["sha256"]
            for k, r in before.items()
            if r["class_id"] not in (127, 575)
        )
    ):
        raise ValueError("The interlock drawing changed protected records.")
    for field in getattr(compiler, "saved_parameters", ()):
        k = field["class"] << 22 | field["instance"]
        prop = field["property"]
        if value_bytes(compiler.application, before[k], prop) != value_bytes(
            candidate, after[k], prop
        ):
            raise ValueError("A retained setting differs from the effective source.")
    if mode == "fan-command":
        root = candidate.reader.diagram(graph["root_ref"], retained_activity_refs=True)
        verify_output_reader(candidate, {item["index"]: item for item in root["blocks"]}, graph)
    graph.update(
        heat_proof=mode,
        zone_state=zone,
        parallel_fan=mode != "inline-flow",
        controls_outputs=not shadow,
    )
    return image, graph, types, history


def pair(files, first, *, mode, zone, low_gain=False):
    from .native_inline_grouped_readback import duration_plan, selection
    from .native_reheat_60_pair import verify_heat_pair

    observed, shadow, types, history = _compile(files, first, mode, zone, low_gain, True)
    control, graph, _, _ = _compile(files, first, mode, zone, low_gain, False)
    link = verify_heat_pair(observed, control, graph)
    plan = {
        "observation_sha256": sha(observed),
        "signals": selection(observed, shadow),
        "expected_timers": duration_plan(
            observed, {"compilation": shadow, "grouped_request": {"sampling": "alternating-pulses"}}
        ),
        "sampled": False,
    }
    return (
        observed,
        control,
        {
            "profile": "coil-heat-proof/1",
            "observation": shadow,
            "control": graph,
            "connection_review": link,
            "observation_readback": plan,
            "inputs_sha256": {str(i): sha(files[i]) for i in (3, 11, 12)},
            "historical_results": history,
            "parameter_qualification": types,
            "controller_queries": False,
            "physical_proof_verified": False,
            "production_transfer_qualified": False,
        },
    )


def local_review(files, options, layout, prototype):
    from .native_reheat_60 import history_bundle

    parallel = options.command == "parallel-reheat-draft"
    if (
        options.purpose not in ("observe", "control")
        or options.heat_proof
        not in (
            ("fan-command", "fan-status", "inline-unused-fan") if parallel else ("inline-flow",)
        )
        or layout != "ordered-activities"
        or prototype is not None
        or getattr(options, "sampling", "alternating-pulses") != "alternating-pulses"
        or any(
            getattr(options, k, False)
            for k in ("variable_speed", "check_fan_output", "early_taper")
        )
        or getattr(options, "master_instance", None) is not None
    ):
        raise ValueError(
            "Select built-in ordered activities, alternating pulses and a matching heat proof."
        )
    observed, control, report = pair(
        files,
        options.first_instance,
        mode=options.heat_proof,
        zone=getattr(options, "zone_state", False),
        low_gain=getattr(options, "low_gain", False),
    )
    report["purpose"] = options.purpose
    candidate = control if options.purpose == "control" else observed
    report["output_sha256"] = sha(candidate)
    if report["historical_results"]:
        return history_bundle(files, options, candidate, report)
    return candidate, report


def validate_selection(options):
    mode = getattr(options, "heat_proof", None)
    zone = getattr(options, "zone_state", False)
    if mode is None:
        if zone:
            raise ValueError("Select an explicit interlock for the zone-state drawing.")
        return
    if (
        mode not in ("fan-status", "fan-command", "inline-flow", "inline-unused-fan")
        or options.parallel_fan is not (mode in ("fan-status", "fan-command", "inline-unused-fan"))
        or (zone and mode in ("inline-flow", "inline-unused-fan"))
        or (mode == "fan-command" and not zone)
        or options.sampling != "alternating-pulses"
        or getattr(options, "early_taper", False)
        or getattr(options, "parallel_archive_sha256", None)
        or getattr(options, "prototype_source", "built-in") != "built-in"
        or getattr(options, "layout", "ordered-activities") != "ordered-activities"
    ):
        raise ValueError(
            "The reviewed interlock requires matching fan inputs and built-in ordered alternating pulses."
        )


def reviewed(files, options, purpose):
    from .native_inline_primitives import VERSION
    from .native_snapshot_restore import merged

    validate_selection(options)
    if purpose not in ("observe", "control") or not options.heat_proof:
        raise ValueError("Select an observation or control drawing and explicit heat proof.")
    _, app, _, _, qualification = merged(files)
    from . import native_reheat_60_pilot as fx

    fmt = app.summary()["format_versions"]
    legacy = fmt == fx.FORMAT
    if legacy and not fx.selected(options):
        raise ValueError("The release-60 transfer requires the floating fan profile.")
    if not legacy and fmt != {"acs": 62, "dmcs": 62}:
        raise ValueError("Select a supported controller drawing.")
    observed, control, result = pair(
        files,
        options.first_instance,
        mode=options.heat_proof,
        zone=options.zone_state,
        low_gain=options.low_gain,
    )
    shadow = purpose == "observe"
    graph = result["observation" if shadow else "control"]
    if (
        (legacy and not zone_floating(graph))
        or result["historical_results"]
        or qualification != result["parameter_qualification"]
        or (graph["valve_wiring"]["output_type"] == "floating" and not options.zone_state)
    ):
        raise ValueError(
            "A matching reviewed wiring profile and full parameter qualification are required."
        )
    if not options.parallel_fan:
        # Presence of parallel_fan identifies a fan observation in transfer receipts.
        graph = {k: v for k, v in graph.items() if k != "parallel_fan"}
    report = {
        "profile": result["profile"],
        "purpose": purpose,
        "sampling": "alternating-pulses",
        "layout": "ordered-activities",
        "inputs_sha256": result["inputs_sha256"],
        "primitive_catalogue": fx.CATALOGUE if legacy else VERSION,
        "compilation": graph,
        "parameter_qualification": qualification,
        "parallel_fan": options.parallel_fan,
        "controller_queries": False,
        "physical_proof_verified": False,
        "production_transfer_qualified": False,
    }
    if not shadow and options.parallel_fan:
        (change,) = result["connection_review"]["connections"]
        report["comparison"] = {
            **change,
            "destination": "HTG-O",
            "fan_wiring_unchanged": True,
            "changed_connections": 1,
            "observed_sha256": sha(MoiIdentity(observed).data),
            "controlled_sha256": sha(MoiIdentity(control).data),
        }
    return (observed if shadow else control), report


def zone_floating(graph):
    wiring = graph.get("valve_wiring", {})
    drive = wiring.get("floating_valve") or {}
    return (
        graph.get("heat_proof") == "fan-status"
        and graph.get("zone_state") is True
        and graph.get("parallel_fan") is True
        and wiring.get("output_type") == "floating"
        and drive.get("terminals") == [2, 3]
        and drive.get("stroke_seconds", 0) > 0
    )
