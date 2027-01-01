"""Connect an observed proportional inline drawing while preserving its current settings."""

import copy
from collections import Counter
from datetime import UTC, datetime, timedelta
from functools import partial

from bacpypes3.primitivedata import ObjectIdentifier, Unsigned
from pydantic import Field, StrictBool, model_validator

from . import native_heating_flow_handoff as flow_hold
from . import native_inline_draft as draft
from . import native_inline_grouped as grouped
from . import native_inline_grouped_readback as readback
from . import native_inline_monitor_transfer as monitor
from . import native_inline_shadow as shadow
from . import native_parallel_revision as revision
from . import native_parallel_valve_history as measured
from . import native_preflight_reads as preflight
from . import native_snapshot_restore as restore
from . import native_valve_prefix as prefix
from . import native_valve_response_change as response_change
from .application_preservation import runtime_parameter_changes
from .application_store import PROFILE as APPLICATION_PROFILE
from .application_store import utc
from .device_details import DeviceDetailsRequest
from .models import StrictModel
from .moi_application import _structs
from .moi_identity import MoiIdentity, seal, sha
from .moi_parameters import ParameterApplication
from .native_discharge_response import response_for, selected
from .native_inputs import archive
from .property_evidence import PropertyEvidence

PROFILE = "native-grouped-proportional-valve/1"
KIND = "inline-grouped-valve"
CONFIRMATION = "valve_connection_confirmed"
scope = monitor.allocation_scope
guard_network_commands = grouped.guard_network_commands


class ValveReview(DeviceDetailsRequest):
    slow_routed_transfer: StrictBool = Field(default=False, exclude_if=lambda v: not v)
    previous_valve: response_change.PreviousValve | None = None
    early_taper: StrictBool = False
    low_gain: StrictBool = False
    fan_history_binding_sha256: restore.Hash | None = None
    parallel_fan: StrictBool = False
    local_unoccupied_module: str | None = Field(default=None, pattern=monitor.MODULE)
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    capture_id: restore.Identifier
    snapshot_sha256: restore.Hash
    observation_receipt_id: restore.Identifier | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    prior_parallel: revision.PriorParallel | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    recovered_valve_receipt_id: restore.Identifier | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    observation_sha256: restore.Hash
    control_draft_sha256: restore.Hash
    scheduled_reissue_object: str | None = Field(default=None, pattern=grouped.INPUT)
    heating_flow_hold: flow_hold.HeatingFlowHold | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    auto_reissue_object: str | None = Field(default=None, pattern=grouped.INPUT)
    routed_valve_reads: StrictBool = False
    verify_missing_block: StrictBool = Field(default=False, exclude_if=lambda v: not v)
    deliver_absent_block: StrictBool = Field(default=False, exclude_if=lambda v: not v)
    verify_first_block: StrictBool = Field(default=False, exclude_if=lambda v: not v)
    check_prefix_progress: StrictBool = Field(default=False, exclude_if=lambda v: not v)

    @model_validator(mode="after")
    def single_source(self):
        flow_hold.selection(self)
        if (self.prior_parallel is None) == (self.observation_receipt_id is None):
            raise ValueError("Select one observed drawing or one prior parallel revision.")
        return self


class ValveApply(StrictModel):
    heating_flow_owner_confirmed: StrictBool = Field(default=False, exclude_if=lambda v: not v)
    slow_routed_confirmed: StrictBool = Field(default=False, exclude_if=lambda v: not v)
    response_change_confirmed: StrictBool = False
    fan_history_confirmed: StrictBool = False
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{32}$")
    review_sha256: restore.Hash
    valve_connection_confirmed: StrictBool
    application_transfer_confirmed: StrictBool
    recover_missing_file_reply: StrictBool = False
    block_readback_confirmed: StrictBool = Field(default=False, exclude_if=lambda v: not v)
    absent_block_confirmed: StrictBool = Field(default=False, exclude_if=lambda v: not v)
    first_block_confirmed: StrictBool = Field(default=False, exclude_if=lambda v: not v)
    prefix_progress_confirmed: StrictBool = Field(default=False, exclude_if=lambda v: not v)


def receipt_fields(options):
    exclude = {"operation_id"}
    if options.previous_valve is None:
        exclude.add("previous_valve")
    if not options.early_taper:
        exclude.add("early_taper")
    if not options.low_gain:
        exclude.add("low_gain")
    if options.fan_history_binding_sha256 is None:
        exclude.add("fan_history_binding_sha256")
    if not options.parallel_fan:
        exclude.add("parallel_fan")
    if not options.routed_valve_reads:
        exclude.add("routed_valve_reads")
    if options.local_unoccupied_module is None:
        exclude.add("local_unoccupied_module")
    return {"valve_request": options.model_dump(exclude=exclude)}


def drawing_changes(observed, controlled, graph):
    """Compare the independently compiled, parent-first observe and control drawings."""
    before, after = restore.records(observed), restore.records(controlled)
    new = after.keys() - before.keys()
    changes = {
        oid for oid in before.keys() & after.keys() if before[oid]["sha256"] != after[oid]["sha256"]
    }
    layout = graph["activity_layout"]
    if (
        graph["shadow"] is not False
        or graph["old_wires_replaced"] != 2
        or not graph["verified_native_structure"]
        or not layout["flattened_schedule_verified"]
        or layout["record_order"] != "parent-first"
        or layout["root_members"] > 200
        or layout["largest_activity_members"] > 200
        or layout["record_count"] != len(after)
        or len(after) > 2550
        or graph["valve_wiring"]["output_type"] != "analog"
        or graph["added_records"] > 1200
        or len(new) != 1
        or list(before) != [i for i in after if i not in new]
        or Counter(before[key]["class_id"] for key in changes) != Counter({575: 1, 536: 2})
    ):
        raise ValueError("The two grouped drawings do not have the expected record delta.")
    added = after[next(iter(new))]
    extra = controlled.reader.scalar(added, 75)
    if (
        added["class_id"] != 527
        or not extra
        or not extra.startswith("analog-value,")
        or controlled.reader.scalar(added, 2390) != "Inline protected valve command"
        or extra not in graph["added_objects"]
    ):
        raise ValueError("The only additional record must be the protected output port.")
    for k in changes:
        a, b = before[k], after[k]
        if a["properties"].keys() != b["properties"].keys():
            raise ValueError("Activation cannot change the property inventory.")
        changed = {
            pid
            for pid in a["properties"]
            if restore.value_bytes(observed, a, pid) != restore.value_bytes(controlled, b, pid)
        }
        if a["class_id"] == 575:
            if (
                changed != {3118}
                or a["offset"] != observed.reader.records[graph["root_ref"]]["offset"]
            ):
                raise ValueError("Only the two connections may change at the root.")

            def wires(item):
                return Counter(
                    tuple(map(int, v))
                    for v in _structs(item["properties"][3118]["tags"], (Unsigned,) * 4)
                )

            left, right = wires(a), wires(b)
            removed, added_edges = list((left - right).elements()), list((right - left).elements())
            existing = [tuple(item["before"]) for item in graph["control_edges"]]
            if (
                len(removed) != 2
                or len(added_edges) != 2
                or Counter(removed) != Counter(existing)
                or len({item[2:] for item in removed}) != 2
                or {item[2:] for item in removed} != {item[2:] for item in added_edges}
                or any(
                    sum(n for wire, n in side.items() if wire[2:] == old[2:]) != 1
                    for side in (left, right)
                    for old in removed
                )
            ):
                raise ValueError(
                    "The existing valve and permission destinations must be unchanged."
                )
        elif not changed or not changed.issubset({3117, 3118, 3184, 3375, 3383, 3384}):
            raise ValueError("A calculation changed outside its native drawing properties.")
    return (
        changes | new,
        extra,
        [
            {"before": list(a), "after": list(next(b for b in added_edges if b[2:] == a[2:]))}
            for a in sorted(removed)
        ],
    )


def _retained_tuning(storage, source, files):
    """Compare the current settings to the verified non-actuating installation."""
    from . import native_inline_sampling_proof as sampling

    receipt = storage.receipt(source["id"])
    intent, result = sampling.completed(
        receipt, source["identity"], source["target"], grouped.KIND, grouped.PROFILE
    )
    if (
        intent != source
        or result.get("preservation", {}).get("controls_outputs") is not False
        or result["preservation"].get("existing_control_connections_preserved") is not True
        or result["preservation"].get("native_graph_verified") is not True
        or not result.get("verification_capture_id")
    ):
        raise ValueError("Select the verified parallel observation for this station.")
    capture, prior = sampling.checked_capture(
        storage, result["verification_capture_id"], source["identity"], source["target"]
    )
    original = MoiIdentity(prior[3])
    if sha(original.data) != intent["native_payload_sha256"]:
        raise ValueError("The retained observation does not match the installed application.")
    # Validate the verified starting point independently. The interval check
    # reopens the same file and directory, requiring updated, finite PRAC values.
    _, counters, _ = runtime_parameter_changes(
        original, ParameterApplication(prior[3], prior[11], prior[12])
    )
    restore.qualify_restore_counters(prior, counters)
    interval = sampling._tuning_interval(prior, prior, files)
    previous, current = (restore.current_guard(f)[1] for f in (prior, files))
    if len(previous) != len(current) or any(
        {**old, "value": new["value"]} != new or new["value"] < old["value"]
        for old, new in zip(previous, current, strict=True)
    ):
        raise ValueError("The verified fan counter history changed or decreased.")
    # Exclude only the reviewed selectors from a full expanded record comparison.
    # In particular, a pressure or occupancy change cannot ride along with tuning.
    allowed = {(row["object"], row["property"]) for row in interval["updated_prac_parameters"]}
    old_app, new_app = (restore.merged(f)[1] for f in (prior, files))
    left, right = restore.records(old_app), restore.records(new_app)
    for row in current:
        if row["class"] in (239, 242):
            obj = left[(row["class"] << 22) | row["instance"]]
            allowed.add((old_app.reader.scalar(obj, 75), row["property"]))
    if list(left) != list(right):
        raise ValueError("The tuned observation record order changed.")
    for key, row in left.items():
        if row["sha256"] == right[key]["sha256"]:
            continue
        if row["properties"].keys() != right[key]["properties"].keys() or any(
            (old_app.reader.scalar(row, 75), pid) not in allowed
            and restore.value_bytes(old_app, row, pid)
            != restore.value_bytes(new_app, right[key], pid)
            for pid in row["properties"]
        ):
            raise ValueError("An unrelated parameter changed with the saved tuning.")
    return {"capture_id": capture["id"], **interval}


def connect(
    files,
    observation,
    control,
    graph,
    *,
    parallel_proof=None,
    measured_pair=None,
    returned=None,
    verified_observation=None,
):
    """Use current saved values, never values copied back from the earlier drawing."""
    old, expected = MoiIdentity(observation), MoiIdentity(control)
    stored = MoiIdentity(files[3])
    if returned is not None:
        if (
            sha(old.data) != returned["observation_sha256"]
            or sha(stored.data) != returned["native_sha256"]
        ):
            raise ValueError("The current application differs from the verified return.")
    elif old.data != stored.data:
        raise ValueError("The running program differs from the reviewed observation.")
    _, current, runtime, report, qualification = restore.merged(files)
    tuning = {}
    if (
        parallel_proof is not None
        and returned is None
        and verified_observation is not None
        and any(
            p["class"] == 252 and p["property"] in (3414, 3415)
            for p in report["changed_parameters"]
        )
    ):
        tuning = {"retained_tuning": _retained_tuning(*verified_observation, files)}
    else:
        _, counters, _ = runtime_parameter_changes(stored, runtime)
        restore.qualify_restore_counters(files, counters)
    if parallel_proof is not None:
        from .native_parallel_connection import drawing_changes as parallel_change

        if measured_pair is not None:
            from .native_parallel_history import with_history

            unadjusted, binding = measured_pair
            if (
                sha(unadjusted) != binding["unadjusted_sha256"]
                or sha(observation) != binding["result_sha256"]
                or with_history(unadjusted, binding["measurement"]) != observation
            ):
                raise ValueError("The fan observation does not reproduce its measured history.")
            changed, extra, replacements = parallel_change(
                MoiIdentity(unadjusted), expected, graph, parallel_proof
            )
            expected = MoiIdentity(with_history(control, binding["measurement"]))
            left, right = restore.records(old), restore.records(expected)
            if (
                list(left) != list(right)
                or {key for key in left if left[key]["sha256"] != right[key]["sha256"]} != changed
            ):
                raise ValueError("Carrying fan history changed another control connection.")
        else:
            changed, extra, replacements = parallel_change(old, expected, graph, parallel_proof)
    else:
        if measured_pair is not None:
            raise ValueError("Measured fan history requires the paired parallel drawings.")
        changed, extra, replacements = drawing_changes(old, expected, graph)
    live, prior, revised = map(restore.records, (current, old, expected))
    if any(live[k]["sha256"] != prior[k]["sha256"] for k in changed if k in live):
        raise ValueError("A saved value overlaps a changed drawing record.")
    desired = []
    for key in revised:
        app, record = (expected, revised[key]) if key in changed else (current, live[key])
        desired.append(app.data[record["offset"] : record["end_offset"]])
    image = archive(current, desired)
    reread = MoiIdentity(image)
    check = restore.records(reread)
    if (
        list(check) != list(revised)
        or reread.data[:14] != expected.data[:14]
        or any(
            check[k]["sha256"] != (revised[k] if k in changed else live[k])["sha256"]
            for k in revised
        )
        or reread.instance != current.instance
        or reread.summary()["name"] != current.summary()["name"]
    ):
        raise ValueError("Connection changed an unrelated native record or its order.")
    return image, {
        "profile": PROFILE,
        "added_objects": [extra] if extra is not None else [],
        **({"parallel_fan": True} if parallel_proof is not None else {}),
        "connections": replacements,
        "original_record_count": len(live),
        "expanded_increase": len(reread.data) - len(current.data),
        "native_sha256": sha(reread.data),
        **tuning,
        "parameter_qualification": qualification,
        "controls_outputs": True,
        "field_execution_verified": False,
    }


def binding(native, options, identity, *, history=None):
    from .native_returned_calculation import binding as returned_binding

    read = readback.GroupedReadback(
        **options.model_dump(include=set(DeviceDetailsRequest.model_fields)),
        operation_id="bind-grouped-readback",
        receipt_id=options.observation_receipt_id,
    )
    source, observation = readback.reviewed(native, read)
    if source["identity"] != identity:
        raise ValueError("This observation belongs to a different controller.")
    recovery_id = options.recovered_valve_receipt_id
    if history is not None:
        # Reconstruct even years later. A past receipt can never authorize a fresh application.
        if history["evidence_sha256"] != options.observation_sha256:
            raise ValueError("The grouped observation reference changed.")
        if history.get("returned_calculation") != returned_binding(
            native, source, recovery_id, historical=True
        ):
            raise ValueError("The historical observation differs from its original return.")
        return source, observation, history
    station = next(
        (
            r["intent"]
            for r in native.storage.receipts(include_events=False)
            if r["intent"]["target"] == source["target"]
        ),
        None,
    )
    expected = (
        native.storage.receipt(recovery_id, include_events=False)["intent"]
        if recovery_id
        else source
    )
    if station != expected or source["connector_config"] != native.bacnet.config:
        raise ValueError("Select the latest grouped observation on this connection.")
    proof = readback.latest(native, source, observation, recovered_valve_receipt_id=recovery_id)
    if proof["evidence_sha256"] != options.observation_sha256:
        raise ValueError("Review the latest matching grouped observation.")
    return (
        source,
        observation,
        {
            key: proof[key]
            for key in (
                "receipt_id",
                "evidence_sha256",
                "last_restore_time",
                "finished_at",
                "comparison",
                *(("returned_calculation",) if recovery_id else ()),
            )
        },
    )


def compile_valve(native, options, identity, files, *, history=None):
    if options.verify_first_block and not options.check_prefix_progress:
        raise ValueError("First block checks require the reviewed progress checks.")
    if options.check_prefix_progress and not options.deliver_absent_block:
        raise ValueError("Prefix progress checks require reviewed absent block handling.")
    if options.deliver_absent_block and not (
        options.verify_missing_block and options.slow_routed_transfer
    ):
        raise ValueError("Absent block delivery requires slow pacing and staged block readback.")
    if options.verify_missing_block and (
        options.previous_valve is not None
        or not options.parallel_fan
        or not options.routed_valve_reads
        or not options.dnet
        or not options.router
    ):
        raise ValueError("Block readback is limited to a routed parallel valve connection.")
    if options.prior_parallel is not None:
        return revision.compile_revision(native, options, identity, files)
    if options.previous_valve is not None:
        if options.recovered_valve_receipt_id:
            raise ValueError("A response change cannot use a returned calculation.")
        return response_change.compile_change(native, options, identity, files, history)
    source, observation, proof = binding(native, options, identity, history=history)
    restored = proof.get("returned_calculation")
    if restored and restored["control_draft_sha256"] != options.control_draft_sha256:
        raise ValueError("Use the same control drawing as the interrupted connection.")
    req = source["grouped_request"]
    flow_hold.match_observation(options, req, source["compilation"])
    paced = (
        bool(restored or req.get("combined_observation"))
        and source["target"].get("dnet") is not None
    )
    if options.verify_missing_block and not paced:
        raise ValueError("A reviewed paced transfer is required for block readback.")
    if (
        req.get("early_taper", False) is not options.early_taper
        or req.get("low_gain", False) is not options.low_gain
        or response_for(source["compilation"]) != selected(options)
    ):
        raise ValueError("Match the discharge response to the observed application.")
    if (
        req.get("parallel_fan", False) is not options.parallel_fan
        or source["compilation"].get("parallel_fan", False) is not options.parallel_fan
    ):
        raise ValueError("Match the parallel fan profile to the observed application.")
    if req.get("local_unoccupied_module") != options.local_unoccupied_module:
        raise ValueError("The local fallback module differs from the observation.")
    control, report = draft.from_captures(
        native,
        draft.RetainedExport(
            **{k: req[k] for k in monitor.MonitorReview.model_fields if k != "operation_id"},
            operation_id="compare-grouped-control",
            prototype_source="built-in",
            early_taper=options.early_taper,
            low_gain=options.low_gain,
            parallel_fan=options.parallel_fan,
            heat_proof=req.get("heat_proof"),
            zone_state=req.get("zone_state", False),
            purpose="control",
            sampling=req.get("sampling", "completed-second"),
            layout="ordered-activities",
            include_identifier_counts=True,
            review_sha256=options.control_draft_sha256,
        ),
    )
    base, graph = source["compilation"], report["compilation"]
    if response_for(base) != response_for(graph):
        raise ValueError("The observed and connected discharge responses differ.")
    if (
        base.get("heat_proof") != graph.get("heat_proof")
        or base.get("zone_state") != graph.get("zone_state")
        or report["identity"] != identity
        or req["capture_id"] != source["review_capture_id"]
        or any(
            base[k] != graph[k]
            for k in ("runtime", "new_avs", "points", "root_ref", "valve_wiring", "first_instance")
        )
    ):
        raise ValueError(
            "The reviewed control draft does not use the observed devices and signals."
        )
    measured_pair = None
    if "fan_history" in base:
        previous = grouped.GroupedReview(**req, operation_id="compare-grouped-fan-history")
        measured_pair = grouped.local_review(native, previous), base["fan_history"]
    payload, summary = connect(
        files,
        observation,
        control,
        graph,
        parallel_proof=report["comparison"] if options.parallel_fan else None,
        measured_pair=measured_pair,
        returned=restored,
        verified_observation=(native.storage, source),
    )
    if "retained_tuning" in summary and not (options.fan_history_binding_sha256 or measured_pair):
        raise ValueError("Compare the actual fan totals before carrying updated tuning.")
    identifiers = draft.compare_identifiers(observation, payload)
    if (
        identifiers["added"] != (0 if options.parallel_fan else 1)
        or identifiers["removed"]
        or identifiers["proposed"]["additional_declarations"]
        != identifiers["original"]["additional_declarations"]
    ):
        raise ValueError("Activation must preserve identifiers and add only the reviewed ports.")
    return payload, {
        **summary,
        **({k: graph[k] for k in ("heat_proof", "zone_state")} if graph.get("heat_proof") else {}),
        **response_for(graph).fields(),
        **(
            {
                "occupancy_history_object": base["fan_history"]["measurement"]["points"][
                    "temporary_occupancy"
                ]["object"]
            }
            if measured_pair and previous.include_occupancy
            else {}
        ),
        **(
            {"measured_observation_sha256": base["fan_history"]["evidence_sha256"]}
            if measured_pair
            else {}
        ),
        "observation": proof,
        **grouped.spacing(options, paced),
        **(
            {
                "block_readback_policy": prefix.policy(
                    options.deliver_absent_block,
                    options.check_prefix_progress,
                    options.verify_first_block,
                )
            }
            if options.verify_missing_block
            else {}
        ),
        "root": graph["root_ref"],
        "target": source["target"],
        "control_draft_sha256": options.control_draft_sha256,
        "points": graph["points"],
        "new_avs": graph["new_avs"],
        "identifier_counts": identifiers,
        "selectors": readback.selection(observation, base)["control"],
        **({"routed_valve_reads": True} if options.routed_valve_reads else {}),
    }


async def guard(native, session, identity, compilation):
    if "prior_parallel" in compilation:
        return await revision.guard(native, session, identity, compilation)
    if "response_change" in compilation:
        return await response_change.guard(native, session, identity, compilation)
    evidence = compilation["observation"]
    source = native.storage.receipt(evidence["receipt_id"])["intent"]
    lost = []

    async def verify_station():
        with readback.observation.identity_budget(session, source, "controller-time", missed=lost):
            return await readback.identity(native, session, source)

    if (
        source["identity"] != identity
        or source["target"] != compilation["target"]
        or await verify_station() != evidence["last_restore_time"]
    ):
        raise ValueError("The observed application has restarted or its identity changed.")
    parallel = compilation.get("parallel_fan", False)
    if parallel:
        if compilation["added_objects"] or source["compilation"].get("parallel_fan") is not True:
            raise ValueError(
                "A parallel fan valve needs a verified change to the valve wire with no new objects."
            )
        await monitor.operating_state(
            native, session, identity, source["compilation"], grouped_observation=True
        )
    budget = await grouped.budget(native, session, identity, compilation)
    if not parallel:
        await shadow.confirm_absence(native, session, compilation["added_objects"])
    selection = compilation["selectors"]
    misses = []
    if response_for(compilation) != response_for(source["compilation"]):
        raise ValueError("The observed and connected discharge responses differ.")
    assess = readback.assessment(compilation)
    routed = compilation.get("routed_valve_reads") is True
    if routed:
        assess = partial(assess, routed=True)
    rows = await readback.control_trace(native, session, selection, missed=misses, assess=assess)
    confirmation = assess(rows, selection, missed=misses)
    if confirmation["status"] != "matched" or confirmation["unfilled_reads"]:
        reasons = ", ".join(sorted(confirmation["errors"])) or confirmation["status"]
        raise ValueError(
            "Confirm a complete healthy operating window and matching valve response. "
            f"Stable readings {confirmation['stable_reads']}, unfilled readings "
            f"{confirmation['unfilled_reads']}, result {reasons}."
        )
    current = await grouped.budget(native, session, identity, compilation)
    if any(current[k] != budget[k] for k in ("allocator", "maximum", "allocated")):
        raise ValueError("The live allocation changed during the controller review.")
    if (
        await verify_station() != evidence["last_restore_time"]
        or readback.latest(
            native,
            source,
            grouped.reconstruct(native, source),
            recovered_valve_receipt_id=evidence.get("returned_calculation", {}).get("receipt_id"),
        )["evidence_sha256"]
        != evidence["evidence_sha256"]
    ):
        raise ValueError("The grouped observation or startup changed during the live check.")
    native.path._guard(session)
    if parallel:
        await monitor.operating_state(
            native, session, identity, source["compilation"], grouped_observation=True
        )
    return {
        "capacity": current,
        "response": confirmation,
        **(
            {
                "routed_valve_reads": True,
                "longest_poll_seconds": max(row["received"] - row["requested"] for row in rows),
            }
            if routed
            else {}
        ),
        "confirmed_absent": len(compilation["added_objects"]),
        "last_restore_time": evidence["last_restore_time"],
        **({"missed_control_polls": misses} if misses else {}),
        **({"missed_identity_reads": lost} if lost else {}),
    }


async def review(native, options):
    from .native_applications import PLAN_SECONDS, backup_effects

    async with native.operation(options.operation_id, "review-grouped-valve"):
        native.available(options)
        capture, files = native.check_capture(options)
        if capture["evidence_sha256"] != options.snapshot_sha256:
            raise ValueError(
                "Capture and select the installed observation before connecting the valve."
            )
        _, source = native.restore_source(
            {
                "restore_capture_id": options.capture_id,
                "restore_snapshot_sha256": options.snapshot_sha256,
            }
        )
        restore.require_restore_source(source)
        identity = capture["identity"]
        image, graph = compile_valve(native, options, identity, files)
        config, app = copy.deepcopy(native.bacnet.config), native.bacnet.require()
        async with native.path._path(options) as session:
            PropertyEvidence.pin(session, options.router)
            lost = []
            use_history = measured.required(options, graph)
            if use_history:
                image, graph, misses = await measured.review(
                    native, session, options, capture, files, image, graph
                )
            native.phase("checking grouped valve response and station identity")
            with preflight.scope(session, "valve and station review", lost):
                live = await guard(native, session, identity, graph)
            native.phase("checking valve network input names and command priorities")
            with preflight.scope(session, "valve network input review", lost):
                fallback = await guard_network_commands(
                    native, session, identity, files, graph["root"], options
                )
            if lost:
                live["missed_preflight_reads"] = lost
            if use_history:
                live["fan_history_missed_reads"] = misses
            if fallback:
                live["local_fallback"] = fallback
        device = int(ObjectIdentifier(options.device)[1])
        body = dict(
            profile=APPLICATION_PROFILE,
            operation_profile=PROFILE,
            change_kind=KIND,
            target=native.target(options),
            identity=identity,
            old_instance=device,
            new_instance=device,
            old_name=identity["object-name"],
            new_name=identity["object-name"],
            capture_id=options.capture_id,
            snapshot_sha256=options.snapshot_sha256,
            application_sha256=sha(files[3]),
            static_parameters_sha256=sha(files[11]),
            compilation=graph,
            live_review=live,
            payload_sha256=sha(image),
            collision_check=scope(),
            recovery_source_sha256=source["evidence_sha256"],
            backup_effects=backup_effects(),
            can_apply=True,
            scope=flow_hold.warning(options)
            + (
                "Replace the prior parallel drawing with independent fan proof and the modulating "
                "discharge limit. This restarts the controller and may clear supervisory commands. "
                "Verify the current switch, actuator, priorities and totals after restart."
                if options.prior_parallel is not None
                else "Replace only four response constants and three block labels on the installed "
                "inline valve. Preserve the airflow interlock, I/O and both adjustable limits. "
                "The controller restarts and supervisory commands may clear. Check command "
                "ownership, airflow, valve command, peak discharge and room recovery afterwards."
                if options.previous_valve is not None
                else (
                    (
                        "Verify both fan and temporary occupancy totals after restart. "
                        if graph.get("occupancy_history_object")
                        else "Confirm the measured fan totals and verify them after restart. "
                        if use_history
                        else ""
                    )
                    + (
                        "Use the effective relay command as the heat interlock. Motor status is unverified. "
                        "Connect the interlock and discharge temperature limit to the "
                        if graph.get("heat_proof") == "fan-command"
                        else "Connect the parallel fan proof and discharge temperature limit to the "
                        if options.parallel_fan
                        else "Connect the observed airflow interlock and discharge temperature limit to the "
                    )
                    + "existing proportional output. This transfer restarts control and may clear "
                    "supervisory commands. Check operating conditions and command ownership before "
                    "applying. Verify the running valve, discharge temperature and airflow separately."
                    + (
                        " Allow one new request for a proven absent interior block in this "
                        "restore only. It requires two complete prefix reads and a fresh ACK."
                        if options.deliver_absent_block
                        else ""
                    )
                    + (
                        " If the first reply is missing, continue only after two exact reads "
                        "of that block during this restore. Never resend the first block."
                        if options.verify_first_block
                        else ""
                    )
                    + (
                        " Allow up to five minutes for both reads together. Each interval "
                        "requires fresh controller, restore state and file size checks."
                        if options.check_prefix_progress
                        else ""
                    )
                )
            ),
            connector_config=config,
            created_at=utc(),
            expires_at=(datetime.now(UTC) + timedelta(seconds=PLAN_SECONDS)).isoformat(),
            **receipt_fields(options),
        )
        return native.retain_plan(body, options, app, config)


def validate_review(plan):
    body = plan["body"]
    if (
        not isinstance(plan["options"], ValveReview)
        or body.get("operation_profile") != PROFILE
        or body.get("change_kind") != KIND
        or not body.get("can_apply")
        or body.get("valve_request") != receipt_fields(plan["options"])["valve_request"]
        or ("response_change" in body["compilation"])
        != (plan["options"].previous_valve is not None)
        or body["compilation"].get("parallel_fan", False) is not plan["options"].parallel_fan
        or response_for(body["compilation"]) != selected(plan["options"])
        or body["compilation"].get("fan_history", {}).get("copy_binding_sha256")
        != plan["options"].fan_history_binding_sha256
        or seal(body) != plan["digest"]
    ):
        raise ValueError("The grouped valve review is stale or inconsistent.")
    prefix.confirm_option(
        body,
        plan["options"].verify_missing_block,
        plan["options"].deliver_absent_block,
        plan["options"].check_prefix_progress,
        plan["options"].verify_first_block,
    )


def fresh_compile(native, body, files):
    options = ValveReview(**body["valve_request"], operation_id="fresh-grouped-control")
    original, previous = native.storage.load(options.capture_id)
    if original["evidence_sha256"] != body["snapshot_sha256"]:
        raise ValueError("The grouped observation backup has changed.")
    restore.fresh_current(previous, files)
    output, graph = compile_valve(native, options, body["identity"], files)
    output, graph = measured.replay(native.storage, body, options, files, output, graph)
    if graph != body["compilation"] or sha(output) != body["payload_sha256"]:
        raise ValueError("The grouped valve drawing changed. Capture and review again.")
    return output, graph


def reconstruct(native, intent):
    if (
        intent.get("operation_profile") != PROFILE
        or intent.get("change_kind") != KIND
        or intent.get(CONFIRMATION) is not True
        or intent.get("application_transfer_confirmed") is not True
    ):
        raise ValueError("The receipt has no confirmed grouped valve transfer.")
    prefix.confirm_option(
        intent,
        intent.get("block_readback_confirmed", False),
        intent.get("absent_block_confirmed", False),
        intent.get("prefix_progress_confirmed", False),
        intent.get("first_block_confirmed", False),
    )
    grouped.confirm_spacing(intent, intent.get("slow_routed_confirmed", False))
    options = ValveReview(**intent["valve_request"], operation_id="reopen-grouped-control")
    flow_hold.confirm(options, intent.get("heating_flow_owner_confirmed", False))
    if intent.get("response_change_confirmed", False) is not (options.previous_valve is not None):
        raise ValueError("The response change was not confirmed by this valve receipt.")
    original, files = native.storage.load(intent["backup_id"])
    if (
        original["identity"] != intent["identity"]
        or original["target"] != intent["target"]
        or options.capture_id != intent["review_capture_id"]
        or native.target(options) != intent["target"]
        or options.device != intent["identity"]["device"]
        or not original["source_identity_matches"]
    ):
        raise ValueError("The grouped valve target or capture differs from its receipt.")
    result, summary = compile_valve(
        native, options, intent["identity"], files, history=intent["compilation"]["observation"]
    )
    result, summary = measured.replay(native.storage, intent, options, files, result, summary)
    if (
        summary != intent["compilation"]
        or sha(result) != intent["payload_sha256"]
        or summary["native_sha256"] != intent["native_payload_sha256"]
    ):
        raise ValueError("The grouped valve image differs from its confirmed receipt.")
    return result


def verify(native, intent, files):
    image = reconstruct(native, intent)
    actual = MoiIdentity(files[3])
    if actual.data != MoiIdentity(image).data:
        raise ValueError("The live application differs from the reviewed valve drawing.")
    matched, counters, calculated = runtime_parameter_changes(
        actual, ParameterApplication(files[3], files[11], files[12])
    )
    restore.qualify_restore_counters(files, counters)
    if "fan_history" in intent["compilation"]:
        measured.verify_counters(files, intent["compilation"]["fan_history"])
    return {
        "native_graph_verified": True,
        "controls_outputs": True,
        "saved_parameters_verified": matched["matched_parameters"],
        "runtime_counter_changes": counters,
        "device_calculated_changes": calculated,
        "runtime_valve_response_verified": False,
    }
