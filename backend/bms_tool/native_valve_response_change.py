"""Replace only the response constants of a previously verified inline valve drawing."""

from collections import Counter

from pydantic import Field

from . import native_inline_draft as draft
from . import native_inline_grouped as grouped
from . import native_inline_grouped_readback as readback
from . import native_inline_monitor_transfer as monitor
from . import native_snapshot_restore as restore
from .application_preservation import runtime_parameter_changes
from .device_details import DeviceDetailsRequest
from .models import StrictModel
from .moi_identity import MoiIdentity, sha
from .moi_parameters import ParameterApplication
from .native_discharge_response import EARLY, LOW_GAIN, STANDARD, response_for, selected
from .native_inputs import archive

PROFILE = "inline-response-change/1"


class PreviousValve(StrictModel):
    receipt_id: restore.Identifier
    native_sha256: restore.Hash
    last_restore_time: str = Field(min_length=1, max_length=128)


LABELS = {
    "Inline ten degree throttle band": "Inline forty degree throttle band",
    "Inline even valve five point allowance": "Inline even valve gradual allowance",
    "Inline odd valve five point allowance": "Inline odd valve gradual allowance",
}


def delta(before, after):
    """Compare two independent compilations from the same source, before carrying settings."""
    left, right = restore.records(before), restore.records(after)
    if list(left) != list(right) or before.data[:14] != after.data[:14]:
        raise ValueError("Changing the response cannot change the header, record order or IDs.")
    changes = {}
    names, numbers = Counter(), Counter()
    for key, old in left.items():
        new = right[key]
        if old["sha256"] == new["sha256"]:
            continue
        if old["class_id"] != new["class_id"] or list(old["properties"]) != list(new["properties"]):
            raise ValueError("The response cannot change record types or property membership.")
        fields = [
            p
            for p in old["properties"]
            if restore.value_bytes(before, old, p) != restore.value_bytes(after, new, p)
        ]
        if fields == [2390] and old["class_id"] == 561:
            counts = names
        elif fields == [3113] and old["class_id"] == 526:
            counts = numbers
        else:
            raise ValueError("A response change would alter a wire or another property.")
        field = fields[0]
        values = before.reader.scalar(old, field), after.reader.scalar(new, field)
        counts[values] += 1
        changes[key] = dict(record=key, property=field, previous=values[0], proposed=values[1])
    labels = dict(LABELS)
    profile = EARLY
    if ("Inline ten degree throttle band", "Inline low gain throttle band") in names:
        labels["Inline ten degree throttle band"] = "Inline low gain throttle band"
        profile = LOW_GAIN
    if names != Counter(labels.items()) or numbers != Counter(
        {(2, profile.reset): 1, (5, profile.opening_step): 2, (10, profile.gain): 1}
    ):
        raise ValueError("Only the standard to early taper or low gain changes are supported.")
    return changes


def revise(files, expected_native_sha256, standard, candidate):
    """Preserve the active I/O, saved calibration and limits. Do not install a shadow."""
    active = MoiIdentity(files[3])
    if sha(active.data) != expected_native_sha256:
        raise ValueError("The installed drawing differs from the verified valve connection.")
    old, new = MoiIdentity(standard), MoiIdentity(candidate)
    allowed = delta(old, new)
    _, counters, _ = runtime_parameter_changes(
        active, ParameterApplication(files[3], files[11], files[12])
    )
    restore.qualify_restore_counters(files, counters)
    _, current, _, _, qualification = restore.merged(files)
    stored, live, left, right = map(restore.records, (active, current, old, new))
    if (
        list(left) != list(live)
        or list(left) != list(stored)
        or any(
            stored[k]["sha256"] != left[k]["sha256"] or live[k]["sha256"] != left[k]["sha256"]
            for k in allowed
        )
    ):
        raise ValueError("A saved setting overlaps the reviewed valve response.")
    records = []
    for key in live:
        app, rec = (new, right[key]) if key in allowed else (current, live[key])
        records.append(app.data[rec["offset"] : rec["end_offset"]])
    payload = archive(current, records)
    verified = MoiIdentity(payload)
    check = restore.records(verified)
    ids = draft.compare_identifiers(files[3], payload)
    if (
        verified.reader.errors
        or list(check) != list(live)
        or verified.data[:14] != current.data[:14]
        or any(check[k]["sha256"] != (right if k in allowed else live)[k]["sha256"] for k in live)
        or delta(current, verified) != allowed
        or ids["added"]
        or ids["removed"]
        or ids["original"] != ids["proposed"]
    ):
        raise ValueError("The revised heating response changed other controller records.")
    return payload, {
        "changed_fields": list(allowed.values()),
        "parameter_qualification": qualification,
        "original_record_count": len(live),
        "identifier_counts": ids,
        "expanded_increase": len(verified.data) - len(current.data),
        "native_sha256": sha(verified.data),
    }


def latest(native, intent):
    station = next(
        (
            r["intent"]
            for r in native.storage.receipts(include_events=False)
            if r["intent"]["target"] == intent["target"]
        ),
        None,
    )
    if station != intent or intent["connector_config"] != native.bacnet.config:
        raise ValueError("Select the latest valve connection on this controller and route.")


def compile_change(native, options, identity, files, history):
    from . import native_inline_grouped_valve as valve
    from . import native_inline_valve_observation as running

    previous = options.previous_valve
    response = selected(options)
    if response == STANDARD or options.parallel_fan or options.fan_history_binding_sha256:
        raise ValueError("Select early taper or low gain on a standard proportional inline valve.")
    intent = native.storage.receipt(previous.receipt_id)["intent"]
    prior = intent.get("valve_request", {})
    graph = intent.get("compilation", {})
    if (
        intent["change_kind"] != valve.KIND
        or intent["identity"] != identity
        or intent["target"] != native.target(options)
        or intent.get("native_payload_sha256") != previous.native_sha256
        or prior.get("previous_valve") is not None
        or "response_change" in graph
        or prior.get("early_taper")
        or prior.get("low_gain")
        or response_for(graph) != STANDARD
        or prior.get("parallel_fan")
        or prior.get("routed_valve_reads", False) is not options.routed_valve_reads
        or graph.get("parallel_fan")
        or "fan_history" in graph
        or graph.get("observation", {}).get("receipt_id") != options.observation_receipt_id
        or graph["observation"].get("evidence_sha256") != options.observation_sha256
        or prior.get("local_unoccupied_module") != options.local_unoccupied_module
        or prior.get("scheduled_reissue_object") != options.scheduled_reissue_object
        or prior.get("auto_reissue_object") != options.auto_reissue_object
    ):
        raise ValueError("Select this controller's standard valve and its original handoff.")
    if history is None:
        latest(native, intent)
    elif history != graph["observation"]:
        raise ValueError("The original airflow observation changed.")
    request = running.ValveObservation(
        **options.model_dump(include=set(DeviceDetailsRequest.model_fields)),
        operation_id="bind-valve-response",
        receipt_id=previous.receipt_id,
    )
    record, observed, selection = running.reviewed(native, request)
    if record["intent"] != intent or observed["identity"] != identity:
        raise ValueError("The selected valve receipt changed.")
    req = observed["grouped_request"]

    def build(early, digest):
        return draft.from_captures(
            native,
            draft.RetainedExport(
                **{k: req[k] for k in monitor.MonitorReview.model_fields if k != "operation_id"},
                operation_id="compare-valve-response",
                prototype_source="built-in",
                purpose="control",
                early_taper=early and response == EARLY,
                low_gain=early and response == LOW_GAIN,
                sampling=req.get("sampling", "completed-second"),
                layout="ordered-activities",
                include_identifier_counts=True,
                review_sha256=digest,
            ),
        )

    standard, original = build(False, prior["control_draft_sha256"])
    candidate, proposed = build(True, options.control_draft_sha256)
    source = original["compilation"]
    desired = proposed["compilation"]
    if (
        original["identity"] != identity
        or proposed["identity"] != identity
        or source["points"] != graph["points"]
        or response_for(source) != STANDARD
        or response_for(desired) != response
        or any(
            source[key] != desired[key]
            for key in (
                "runtime",
                "new_avs",
                "points",
                "root_ref",
                "valve_wiring",
                "first_instance",
                "control_edges",
            )
        )
    ):
        raise ValueError("The response drawing has different I/O or valve assignments.")
    # reviewed() has rebuilt the previous image and verified the receipt's expanded digest.
    image, summary = revise(files, previous.native_sha256, standard, candidate)
    if readback.selection(image, observed["compilation"])["control"] != selection:
        raise ValueError("The valve or airflow signal selection changed.")
    return image, {
        "profile": valve.PROFILE,
        **summary,
        **response.fields(),
        "response_change": {"profile": PROFILE, **previous.model_dump()},
        **({"routed_valve_reads": True} if options.routed_valve_reads else {}),
        "controls_outputs": True,
        "field_execution_verified": False,
        "added_objects": [],
        "connections": [],
        "observation": graph["observation"],
        "control_draft_sha256": options.control_draft_sha256,
        **{k: graph[k] for k in ("root", "target", "points", "new_avs", "selectors")},
    }


def check_idle(rows, confirmation):
    if (
        not rows
        or confirmation["status"] != "matched"
        or any(
            row["actual_valve"] != 0 or row["proposed_valve"] != 0 or row["duct"] >= row["limit"]
            for row in rows
        )
    ):
        raise ValueError(
            "Wait for zero heat command and discharge below the limit throughout a healthy window."
        )


async def guard(native, session, identity, graph):
    from . import native_inline_grouped_valve as valve
    from . import native_inline_valve_observation as running

    reference = graph["response_change"]
    source = native.storage.receipt(reference["receipt_id"])["intent"]
    base = native.storage.receipt(graph["observation"]["receipt_id"])["intent"]
    if (
        reference["profile"] != PROFILE
        or source["identity"] != identity
        or base["identity"] != identity
        or source["target"] != base["target"]
        or graph["target"] != source["target"]
        or source["native_payload_sha256"] != reference["native_sha256"]
        or response_for(source["compilation"]) != STANDARD
        or response_for(graph) not in (EARLY, LOW_GAIN)
    ):
        raise ValueError("The prior heating response or selected controller changed.")
    lost, misses, recovery = [], [], []

    async def verify_station():
        latest(native, source)
        with readback.observation.identity_budget(session, base, "controller-time", missed=lost):
            if await readback.identity(native, session, base) != reference["last_restore_time"]:
                raise ValueError("The current valve application restarted. Observe it again.")
        limit = int(
            await native.path._read(session, identity["device"], "max-apdu-length-accepted")
        )
        if not 480 <= limit <= 65535:
            raise ValueError("Insufficient read size to confirm the current valve application.")
        await readback.observation.compare_file(
            native, session, source, limit, recovery, grouped=True
        )
        return await grouped.budget(native, session, identity, graph, response_change=True)

    initial = await verify_station()
    # The *installed* response is still standard during review and preflight.
    selectors = readback.selection(valve.reconstruct(native, source), base["compilation"])[
        "control"
    ]
    if selectors != graph["selectors"]:
        raise ValueError("The installed valve signal selection changed.")
    rows = await readback.control_trace(
        native, session, selectors, missed=misses, assess=running.compare
    )
    confirmation = running.compare(rows, selectors, misses)
    check_idle(rows, confirmation)
    current = await verify_station()
    if any(current[k] != initial[k] for k in ("allocator", "maximum", "allocated")):
        raise ValueError("The live allocation changed during valve review.")
    native.path._guard(session)
    return {
        "capacity": current,
        "response": confirmation,
        "confirmed_absent": 0,
        "last_restore_time": reference["last_restore_time"],
        "idle_reads": len(rows),
        **(
            {
                "routed_valve_reads": True,
                "longest_poll_seconds": max(row["received"] - row["requested"] for row in rows),
            }
            if graph.get("routed_valve_reads")
            else {}
        ),
        "missed_control_polls": misses,
        "missed_identity_reads": lost,
        "file_read_recovery": recovery,
    }
