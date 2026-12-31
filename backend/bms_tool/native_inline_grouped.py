"""A new, output-independent trial of the qualified completed-second drawing."""

import copy
from datetime import UTC, datetime, timedelta
from typing import Literal

from bacpypes3.primitivedata import ObjectIdentifier, Unsigned
from pydantic import Field, StrictBool, model_validator

from . import native_inline_draft as draft
from . import native_inline_monitor_transfer as monitor
from . import native_inline_primitives as primitives
from . import native_inline_sampling_proof as proof
from . import native_inline_shadow as shadow
from . import native_preflight_reads as preflight
from . import native_snapshot_restore as restore
from . import native_window_observation as observation
from .application_files import ROUTED_BLOCK_PAUSE, SLOW_ROUTED_BLOCK_PAUSE
from .application_preservation import runtime_parameter_changes
from .application_store import PROFILE as APPLICATION_PROFILE
from .application_store import utc
from .models import StrictModel
from .moi_identity import MoiIdentity, seal, sha
from .moi_parameters import ParameterApplication
from .native_discharge_response import response_for, selected
from .property_evidence import PropertyEvidence

PROFILE = "native-inline-completed-observation/1"
KIND = "inline-grouped-observation"
CONFIRMATION = "grouped_observation_confirmed"
INPUT = r"^multi-state-value,(0|[1-9][0-9]{0,6})$"
scope = monitor.allocation_scope
EXTRA_PREFLIGHT_SECONDS = 10 * 60


class GroupedReview(monitor.MonitorReview):
    heat_proof: Literal["fan-status", "fan-command", "inline-flow", "inline-unused-fan"] | None = (
        Field(default=None, exclude_if=lambda v: v is None)
    )
    zone_state: StrictBool = Field(default=False, exclude_if=lambda v: not v)
    slow_routed_transfer: StrictBool = Field(default=False, exclude_if=lambda v: not v)
    include_occupancy: StrictBool = Field(default=False, exclude_if=lambda v: not v)
    early_taper: StrictBool = False
    low_gain: StrictBool = False
    parallel_fan: StrictBool = False
    fan_history_binding_sha256: restore.Hash | None = None
    sampling: Literal["completed-second", "guarded-second", "alternating-pulses"] = (
        "completed-second"
    )
    prior_observation_receipt: restore.Identifier | None = None
    prior_return_receipt: restore.Identifier | None = None
    local_unoccupied_module: str | None = Field(default=None, pattern=monitor.MODULE)
    paired_allocation_reads: StrictBool = False
    combine_clock_observations: StrictBool = False
    extended_preflight: StrictBool = False
    combined_observation: StrictBool = Field(default=False, exclude_if=lambda v: not v)
    clock_receipt: restore.Identifier | None = Field(default=None, exclude_if=lambda v: v is None)
    flow_receipt: restore.Identifier | None = Field(default=None, exclude_if=lambda v: v is None)
    draft_review_sha256: restore.Hash
    scheduled_reissue_object: str | None = Field(default=None, pattern=INPUT)
    auto_reissue_object: str | None = Field(default=None, pattern=INPUT)

    @model_validator(mode="after")
    def selected_evidence(self):
        from .native_combined_observation import validate

        validate(self)
        from .native_heat_proof import validate_selection

        validate_selection(self)
        if self.heat_proof and not self.combined_observation:
            raise ValueError("An explicit heat proof requires combined observation.")
        if self.zone_state and not (self.include_occupancy and self.fan_history_binding_sha256):
            raise ValueError(
                "Measure fan and occupancy history on the selected zone-state program."
            )
        return self


class GroupedApply(StrictModel):
    slow_routed_confirmed: StrictBool = Field(default=False, exclude_if=lambda v: not v)
    combined_observation_confirmed: StrictBool = Field(default=False, exclude_if=lambda v: not v)
    fan_history_confirmed: StrictBool = False
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{32}$")
    review_sha256: restore.Hash
    grouped_observation_confirmed: StrictBool
    application_transfer_confirmed: StrictBool
    recover_missing_file_reply: StrictBool = False


def spacing(options, paced):
    """Bind an optional longer gap to the review, outside the controller image."""
    if getattr(options, "slow_routed_transfer", False):
        if not (paced and options.dnet and options.router and options.parallel_fan):
            raise ValueError("Slow transfer requires a routed, paced parallel application.")
        return {"routed_block_pause_seconds": SLOW_ROUTED_BLOCK_PAUSE}
    return {"routed_block_pause_seconds": ROUTED_BLOCK_PAUSE} if paced else {}


def confirm_spacing(body, confirmed):
    request = body.get("valve_request") or body.get("grouped_request") or {}
    flag = request.get("slow_routed_transfer", False)
    pause = body["compilation"].get("routed_block_pause_seconds")
    if (
        type(flag) is not bool
        or flag is not confirmed
        or (flag and pause != SLOW_ROUTED_BLOCK_PAUSE)
        or (not flag and pause not in (None, ROUTED_BLOCK_PAUSE))
    ):
        raise ValueError("Confirm the exact transfer spacing from the review.")


def receipt_fields(options):
    exclude = {"operation_id"}
    if not options.early_taper:
        exclude.add("early_taper")
    if not options.low_gain:
        exclude.add("low_gain")
    if options.fan_history_binding_sha256 is None:
        exclude.add("fan_history_binding_sha256")
    if not options.parallel_fan:
        exclude.add("parallel_fan")
    if options.prior_observation_receipt is None and options.prior_return_receipt is None:
        exclude.update(("prior_observation_receipt", "prior_return_receipt"))
    if options.sampling == "completed-second":
        exclude.add("sampling")
    if options.local_unoccupied_module is None:
        exclude.add("local_unoccupied_module")
    if not options.paired_allocation_reads:
        exclude.add("paired_allocation_reads")
    if not options.combine_clock_observations:
        exclude.add("combine_clock_observations")
    if not options.extended_preflight:
        exclude.add("extended_preflight")
    return {"grouped_request": options.model_dump(exclude=exclude)}


def preflight_window(options, graph, expires):
    """Only the service may use extra time, after a timely one-use confirmation."""
    if not options.extended_preflight:
        return {}
    if (
        graph.get("shadow") is not True
        or graph.get("controls_outputs") is not False
        or graph.get("old_wires_replaced") != 0
        or graph.get("added_records", 0) < 1000
    ):
        raise ValueError("Extended preflight requires a large output-independent observation.")
    cutoff = datetime.fromisoformat(expires) + timedelta(seconds=EXTRA_PREFLIGHT_SECONDS)
    return {"preflight_expires_at": cutoff.isoformat()}


def dispatch_deadline(plan):
    """Never change the token expiration or let a supplied timestamp select a time limit."""
    validate_review(plan)
    return plan["expires"] + (EXTRA_PREFLIGHT_SECONDS if plan["options"].extended_preflight else 0)


def local_review(native, options):
    expected = draft.RetainedExport(
        **options.model_dump(include=set(monitor.MonitorReview.model_fields)),
        prototype_source="built-in",
        early_taper=options.early_taper,
        low_gain=options.low_gain,
        parallel_fan=options.parallel_fan,
        heat_proof=options.heat_proof,
        zone_state=options.zone_state,
        purpose="observe",
        sampling=options.sampling,
        layout="ordered-activities",
        include_identifier_counts=True,
        review_sha256=options.draft_review_sha256,
    )
    return draft.from_captures(native, expected)[0]


def compile_grouped(identity, files, options, trials):
    from .native_combined_observation import combined, plan
    from .native_parallel_totals import supports_command_zone
    from .native_reheat_60_pilot import grouped

    if not grouped(identity, files, options) and not primitives.supports(identity):
        raise ValueError("No matching completed-second drawing profile for this controller.")
    parallel = getattr(options, "parallel_fan", False)
    joint = combined(options)
    if joint:
        if trials != plan(options, identity, files):
            raise ValueError("The combined calculation plan differs from the reviewed source.")
    elif any(trials[k].get("parallel_fan", False) is not parallel for k in ("clock", "airflow")):
        raise ValueError("Both sampling trials must match the parallel fan selection.")
    payload, report = draft.reviewed_draft(files, options, "observe")
    graph = report["compilation"]
    if response_for(graph) != selected(options):
        raise ValueError("The discharge response differs from the reviewed observation.")
    from .native_heat_proof import zone_floating

    if graph.get("heat_proof") != getattr(options, "heat_proof", None) or graph.get(
        "zone_state", False
    ) is not getattr(options, "zone_state", False):
        raise ValueError("The proof or zone profile differs from the review.")
    original, expanded = MoiIdentity(files[3]), MoiIdentity(payload)
    activity = graph["activity_layout"]
    points = graph["added_objects"]
    count = len(points)
    if parallel:
        converters = graph.get("fan_converters", [])
        mode = graph.get("heat_proof")
        relay = mode == "fan-command"
        if relay and not (
            joint
            and supports_command_zone(identity)
            and options.zone_state
            and options.include_occupancy
            and options.fan_history_binding_sha256
        ):
            raise ValueError("Relay-only heat requires a measured release-62 FX zone observation.")
        expected_count = 2 if mode in ("fan-status", "fan-command") else 6
        if mode == "inline-unused-fan":
            if not (
                joint
                and identity["model-name"] == "MS-VMA1630-0"
                and identity["firmware-revision"] == "6.2.0.1054"
                and options.include_occupancy
                and options.fan_history_binding_sha256
                and not options.zone_state
                and "fan_converters" not in graph
            ):
                raise ValueError(
                    "Confirm a single-duct installation and retain all original counters."
                )
            expected_count = 0
        if (
            len(converters) != expected_count
            or len(set(converters)) != expected_count
            or not set(converters).issubset(points)
            or "fan_command" not in graph["points"]
            or ("fan_status" in graph["points"]) == relay
        ):
            raise ValueError("Missing fan signals in the parallel fan drawing.")
    identifiers = draft.compare_identifiers(files[3], payload)
    if (
        graph["shadow"] is not True
        or graph["old_wires_replaced"] != 0
        or graph["verified_native_structure"] is not True
        or (graph["valve_wiring"]["output_type"] != "analog" and not zone_floating(graph))
        or graph["device"] != int(ObjectIdentifier(identity["device"])[1])
        or activity["record_order"] != "parent-first"
        or activity["flattened_schedule_verified"] is not True
        or activity["record_count"] != len(expanded.records)
        or count != len(set(points))
        or count != graph["added_records"]
        or count != len(expanded.records) - len(original.records)
        or identifiers["added"] != count
        or identifiers["removed"] != 0
        or identifiers["proposed"]["additional_declarations"]
        != identifiers["original"]["additional_declarations"]
        or not 0 < count <= (1300 if parallel else 1200)
        or activity["root_members"] > 200
        or activity["largest_activity_members"] > 200
        or len(expanded.records) > 2550
        or len(expanded.data) <= len(original.data)
        or set(points).intersection(graph["points"].values())
    ):
        raise ValueError("The grouped program falls outside the reviewed observation layout.")
    if not joint and (
        trials["airflow"]["monitor_receipt"] != options.flow_receipt
        or trials["clock"]["monitor_receipt"] != options.clock_receipt
        or trials["original_shape"] != proof.application_shape(restore.merged(files)[1])
        or not proof.recovery_matches(options, trials)
    ):
        raise ValueError("The observed sampling trials do not match this program.")
    return payload, {
        **graph,
        **({"parallel_fan": True} if parallel else {}),
        "profile": PROFILE,
        **(
            {"floating_valve": graph["valve_wiring"]["floating_valve"]}
            if zone_floating(graph)
            else {}
        ),
        "original_record_count": len(original.records),
        "expanded_increase": len(expanded.data) - len(original.data),
        "root": graph["root_ref"],
        "primitive_catalogue": report["primitive_catalogue"],
        "parameter_qualification": report["parameter_qualification"],
        "sampling_proof": trials,
        **spacing(options, joint and options.dnet is not None),
        "draft_review_sha256": options.draft_review_sha256,
        "identifier_counts": identifiers,
        "controls_outputs": False,
    }


async def budget(native, session, identity, graph, *, response_change=False):
    device = identity["device"]

    async def read(pid):
        return int(await native.input_atomic(session, device, pid, Unsigned))

    floor, used, maximum, free = (
        await read(787),
        await read(1292),
        await read(1291),
        await read(863),
    )
    points = graph["added_objects"]
    if response_change:
        if (
            points
            or not graph.get("response_change")
            or graph.get("parallel_fan")
            or graph.get("controls_outputs") is not True
            or graph["identifier_counts"]["added"]
            or graph["identifier_counts"]["removed"]
            or graph["connections"]
            or len(graph["changed_fields"]) != 7
        ):
            raise ValueError("The heating response must reuse its entire installed drawing.")
    elif not points and not (
        graph.get("parallel_fan") is True
        and graph.get("controls_outputs") is True
        and graph["identifier_counts"]["added"] == graph["identifier_counts"]["removed"] == 0
        and len(graph["connections"]) == 1
    ):
        raise ValueError("Only a verified parallel valve connection can reuse all identifiers.")
    if (
        not 1
        <= floor
        <= min((int(ObjectIdentifier(point)[1]) for point in points), default=4194302)
    ):
        raise ValueError("The live identifier allocator overlaps the observation drawing.")
    projected = max(used, graph["original_record_count"]) + len(points)
    if (
        not 0 < used < maximum
        or used < graph["original_record_count"] - 1
        or projected * 100 > maximum * 85
        or free <= max(0, graph["expanded_increase"])
    ):
        raise ValueError("The live allocation or memory budget does not fit this drawing.")
    return {
        "allocator": floor,
        "allocated": used,
        "maximum": maximum,
        "projected": projected,
        "free_object_memory_before": free,
        "runtime_fit_proven": False,
    }


async def guard(native, session, identity, compilation, *, paired=False):
    before = await budget(native, session, identity, compilation)
    await monitor.operating_state(native, session, identity, compilation, grouped_observation=True)
    points = compilation["added_objects"]
    if paired:
        await monitor.confirm_paired_absence(native, session, points)
    else:
        await shadow.confirm_absence(native, session, points)
    if (await native.identity(session, identity["device"]))[0] != identity:
        raise ValueError("The controller changed during the grouped identifier review.")
    current = await budget(native, session, identity, compilation)
    if any(current[k] != before[k] for k in ("allocator", "maximum", "allocated")):
        raise ValueError("The live allocation changed during the grouped review.")
    values = await monitor.operating_state(
        native, session, identity, compilation, grouped_observation=True
    )
    report = {"confirmed_absent": len(points), "capacity": current, "values": values}
    if paired:
        report["paired_allocation_reads"] = True
    return report


async def guard_network_commands(native, session, identity, files, root, options):
    return await monitor.guard_network_commands(
        native, session, identity, files, root, options, grouped_observation=True
    )


async def review(native, options):
    from .native_applications import PLAN_SECONDS, backup_effects

    async with native.operation(options.operation_id, "review-grouped-inline-observation"):
        native.available(options)
        capture, files = native.check_capture(options)
        if capture["evidence_sha256"] != options.snapshot_sha256:
            raise ValueError("The source backup changed before the grouped review.")
        original = local_review(native, options)
        _, source = native.restore_source(
            {
                "restore_capture_id": options.capture_id,
                "restore_snapshot_sha256": options.snapshot_sha256,
            }
        )
        restore.require_restore_source(source)
        identity = capture["identity"]
        trials = sampling_plan(native, options, identity, files)
        output, compilation = compile_grouped(identity, files, options, trials)
        if original != output:
            raise ValueError("The reviewed observation is no longer the selected draft.")
        binding = options.fan_history_binding_sha256
        if options.include_occupancy and not (binding and options.parallel_fan):
            raise ValueError("Temporary occupancy history requires a measured parallel fan pair.")
        if binding and not options.parallel_fan:
            raise ValueError("A fan history selection requires a parallel observation.")
        config, app = copy.deepcopy(native.bacnet.config), native.bacnet.require()
        async with native.path._path(options) as session:
            PropertyEvidence.pin(session, options.router)
            lost = []
            if binding:
                from . import native_parallel_history as measured

                native.phase("checking grouped fan history")
                sample, misses = await measured.measure(
                    native,
                    session,
                    capture,
                    files,
                    binding,
                    include_occupancy=options.include_occupancy,
                    command_only=options.heat_proof == "fan-command",
                )
                output, compilation = measured.grouped_copy(
                    capture, files, sample, output, compilation
                )
            station = {"identity": identity, "compilation": compilation}
            native.phase("checking grouped controller identity and allocation")
            with (
                preflight.scope(session, "station and allocation review", lost),
                observation.identity_budget(session, station, "controller-time"),
            ):
                if (await native.identity(session, options.device))[0] != identity:
                    raise ValueError(
                        "The controller identity differs from the grouped draft source."
                    )
                live = await guard(
                    native, session, identity, compilation, paired=options.paired_allocation_reads
                )
                if binding:
                    live["fan_history_missed_reads"] = misses
            native.phase("checking grouped network input names and command priorities")
            with preflight.scope(session, "network input review", lost):
                fallback = await guard_network_commands(
                    native, session, identity, files, compilation["root"], options
                )
            if lost:
                live["missed_preflight_reads"] = lost
            if fallback:
                live["local_fallback"] = fallback
        instance = int(ObjectIdentifier(options.device)[1])
        body = dict(
            profile=APPLICATION_PROFILE,
            operation_profile=PROFILE,
            change_kind=KIND,
            target=native.target(options),
            identity=identity,
            old_instance=instance,
            new_instance=instance,
            old_name=identity["object-name"],
            new_name=identity["object-name"],
            capture_id=options.capture_id,
            snapshot_sha256=options.snapshot_sha256,
            application_sha256=sha(files[3]),
            static_parameters_sha256=sha(files[11]),
            compilation=compilation,
            live_review=live,
            payload_sha256=sha(output),
            collision_check=scope(),
            recovery_source_sha256=source["evidence_sha256"],
            backup_effects=backup_effects(),
            can_apply=True,
            scope=(
                (
                    "Verify all four relay and temporary occupancy totals after restart. "
                    "The effective relay command cannot confirm motor operation. "
                    if options.heat_proof == "fan-command"
                    else "Preserve the six fan and temporary occupancy totals and verify them after restart. "
                    if options.include_occupancy
                    else "Carry the four reviewed fan totals and verify them after restart. "
                    if binding
                    else ""
                )
                + (
                    "Only for a confirmed inline coil. Retain the unused fan objects and observe primary airflow without changing the valve. "
                    if options.heat_proof == "inline-unused-fan"
                    else "Install the parallel fan observation with the existing control connections. "
                    if options.parallel_fan
                    else "Install the grouped inline observation with the existing control connections. "
                )
                + (
                    "Measure timer durations, clock and airflow together on this controller before a separate valve review. "
                    if options.combined_observation
                    else ""
                )
                + "The application transfer temporarily interrupts control. Verify all coordinated "
                "schedule and mode commands after the restart. Verify the running calculation "
                "separately. This action cannot activate a valve command."
            ),
            connector_config=config,
            created_at=utc(),
            expires_at=(datetime.now(UTC) + timedelta(seconds=PLAN_SECONDS)).isoformat(),
            **receipt_fields(options),
        )
        body.update(preflight_window(options, compilation, body["expires_at"]))
        return native.retain_plan(body, options, app, config)


def validate_review(plan):
    body = plan["body"]
    if (
        body.get("operation_profile") != PROFILE
        or body.get("change_kind") != KIND
        or not body.get("can_apply")
        or body.get("grouped_request") != receipt_fields(plan["options"])["grouped_request"]
        or body["compilation"].get("parallel_fan", False) is not plan["options"].parallel_fan
        or response_for(body["compilation"]) != selected(plan["options"])
        or body["compilation"].get("fan_history", {}).get("copy_binding_sha256")
        != plan["options"].fan_history_binding_sha256
        or body.get("live_review", {}).get("paired_allocation_reads", False)
        is not plan["options"].paired_allocation_reads
        or seal(body) != plan["digest"]
        or {k: body[k] for k in ("preflight_expires_at",) if k in body}
        != preflight_window(plan["options"], body["compilation"], body["expires_at"])
    ):
        raise ValueError("The grouped observation review is stale or inconsistent.")


def sampling_plan(native, options, identity, files):
    from .native_combined_observation import combined, plan

    if combined(options):
        if native.has_pending():
            raise ValueError("Resolve the pending transfer before a combined observation.")
        return plan(options, identity, files)
    return proof.history(native, options, identity, files)


def fresh_compile(native, body, files):
    options = GroupedReview(**body["grouped_request"], operation_id="recheck-grouped-review")
    source, original = native.storage.load(options.capture_id)
    if source["evidence_sha256"] != body["snapshot_sha256"]:
        raise ValueError("The grouped original has changed.")
    restore.fresh_current(original, files)
    trials = sampling_plan(native, options, body["identity"], files)
    output, compiled = compile_grouped(body["identity"], files, options, trials)
    if output != local_review(native, options):
        raise ValueError("The grouped observation is no longer the local draft.")
    output, compiled = measured_copy(native.storage, body, options, files, output, compiled)
    if sha(output) != body["payload_sha256"] or compiled != body["compilation"]:
        raise ValueError("The grouped observation or its evidence changed after review.")
    return output, compiled


def measured_copy(storage, body, options, files, output, graph):
    from . import native_parallel_history as measured

    proof = body["compilation"].get("fan_history")
    from .native_parallel_totals import OCCUPANCY

    if options.include_occupancy != (
        OCCUPANCY in (proof or {}).get("measurement", {}).get("points", {})
    ):
        raise ValueError("Selected temporary occupancy history differs from the measured pair.")
    binding = options.fan_history_binding_sha256
    if binding is None:
        if (
            "fan_history" in body["compilation"]
            or "fan_history_confirmed" in body
            or "fan_history_preflight" in body
        ):
            raise ValueError("No fan totals were selected for this grouped drawing.")
        return output, graph
    measured.validate(
        proof,
        body["target"],
        body["identity"],
        options.capture_id,
        options.snapshot_sha256,
        returning=False,
    )
    capture, original = storage.load(options.capture_id)
    if (
        binding != proof["copy_binding_sha256"]
        or options.capture_id != body.get("capture_id", body.get("review_capture_id"))
        or capture["evidence_sha256"] != options.snapshot_sha256
        or files != original
    ):
        raise ValueError("The selected grouped fan history backup changed.")
    if "backup_id" in body:
        measured.confirm_recorded(body, proof)
    return measured.grouped_copy(capture, files, proof["measurement"], output, graph)


def reconstruct(native, intent):
    return reconstruct_stored(native.storage, intent, target=native.target)


def reconstruct_stored(storage, intent, *, target=None):
    if (
        intent.get("operation_profile") != PROFILE
        or intent.get("change_kind") != KIND
        or intent.get(CONFIRMATION) is not True
    ):
        raise ValueError("The receipt has no confirmed grouped observation.")
    options = GroupedReview(**intent["grouped_request"], operation_id="reopen-grouped-observation")
    confirm_spacing(intent, intent.get("slow_routed_confirmed", False))
    if intent.get("combined_observation_confirmed", False) is not options.combined_observation:
        raise ValueError("Missing or inconsistent combined observation confirmation.")
    if response_for(intent["compilation"]) != selected(options):
        raise ValueError("The saved response differs from the observation.")
    before, files = storage.load(intent["backup_id"])
    if (
        before["identity"] != intent["identity"]
        or before["target"] != intent["target"]
        or (target is not None and target(options) != intent["target"])
        or options.model_dump(include={"address", "router", "dnet"}) != intent["target"]
        or options.device != intent["identity"]["device"]
        or not before["source_identity_matches"]
    ):
        raise ValueError("The observation receipt does not identify its original backup.")
    output, graph = compile_grouped(
        intent["identity"], files, options, intent["compilation"]["sampling_proof"]
    )
    output, graph = measured_copy(storage, intent, options, files, output, graph)
    if (
        graph != intent["compilation"]
        or sha(output) != intent["payload_sha256"]
        or sha(MoiIdentity(output).data) != intent["native_payload_sha256"]
    ):
        raise ValueError("The grouped observation differs from its confirmed source.")
    return output


def verify(native, intent, files):
    image = reconstruct(native, intent)
    actual = MoiIdentity(files[3])
    if actual.data != MoiIdentity(image).data:
        raise ValueError("The installed grouped observation differs from its reviewed program.")
    matched, counters, calculated = runtime_parameter_changes(
        actual, ParameterApplication(files[3], files[11], files[12])
    )
    restore.qualify_restore_counters(files, counters)
    if "fan_history" in intent["compilation"]:
        from .native_parallel_history import verify_saved

        verify_saved(files, intent["identity"], intent["compilation"]["fan_history"])
    return {
        "native_graph_verified": True,
        "existing_control_connections_preserved": True,
        "saved_parameters_verified": matched["matched_parameters"],
        "runtime_counter_changes": counters,
        "device_calculated_changes": calculated,
        "runtime_sampling_verified": False,
        "controls_outputs": False,
    }
