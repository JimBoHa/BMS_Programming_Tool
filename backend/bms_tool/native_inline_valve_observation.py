"""Compare running valve commands with the connected inline limiter. No commands or transfers."""

from functools import partial

from pydantic import Field, StrictBool

from . import native_inline_grouped_readback as readback
from . import native_inline_grouped_valve as valve
from . import native_inline_handoff as handoff
from . import native_observation_reads as reads
from . import native_preflight_reads as preflight
from . import native_window_log as log
from . import native_window_observation as observation
from .application_store import utc
from .device_details import DeviceDetailsRequest
from .moi_identity import MoiIdentity, seal
from .native_discharge_response import STANDARD, response_for
from .native_snapshot_restore import Identifier
from .property_evidence import PropertyEvidence

PROFILE = "native-inline-valve-command/1"
PERMISSIONS = {"heat_enable", "flow_proof", "temperature_proof"}


class ValveObservation(DeviceDetailsRequest):
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    receipt_id: Identifier
    expected_settings: readback.ExpectedValveSettings | None = None
    include_permission_inputs: StrictBool = False
    include_network_inputs: StrictBool = False


def permission_selection(image, graph, ordered):
    """Use the original root enable and the two proofs from the connected drawing."""
    app = MoiIdentity(image)
    added = set(graph["added_objects"])
    root = graph["new_avs"]["MAX-DA-T"]["ref"].rpartition(".")[0]

    def find(cls, label, *, original=False):
        matches = []
        for row in app.records:
            if row["class_id"] != cls or app.reader.scalar(row, 2390) != label:
                continue
            oid = app.reader.scalar(row, 75)
            parent = (app.reader.scalar(row, 32527) or "").rpartition(".")[0]
            if (original and parent == root and oid not in added) or (
                not original and oid in added
            ):
                matches.append(oid)
        if len(matches) != 1 or not matches[0]:
            raise ValueError(f"Missing or ambiguous heating permission signal {label}.")
        return [matches[0], 85]

    selected = dict(ordered)
    closing = selected.pop("closing_clock")
    selected.update(
        heat_enable=find(530, "HTG-EN", original=True),
        flow_proof=find(559, "Inline proven average airflow"),
        temperature_proof=find(559, "Inline valid discharge permit"),
    )
    if len({oid for oid, _ in selected.values()}) != len(selected):
        raise ValueError("Heating permission signals must have distinct sources.")
    return {**selected, "closing_clock": closing}


def reviewed(native, options):
    record = native.storage.receipt(options.receipt_id)
    intent = record["intent"]
    result = record.get("latest_readback") or record.get("result") or {}
    preserved = result.get("preservation") or {}
    if (
        record["pending"]
        or intent["id"] != options.receipt_id
        or intent["change_kind"] != valve.KIND
        or intent["target"] != native.target(options)
        or intent["identity"]["device"] != options.device
        or result.get("status") != "verified"
        or result.get("receipt_id") != intent["id"]
        or result.get("operational") is not True
        or result.get("system_status") != 0
        or result.get("native_sha256") != intent["native_payload_sha256"]
        or preserved.get("native_graph_verified") is not True
        or preserved.get("controls_outputs") is not True
    ):
        raise ValueError("Select this controller's verified heating valve connection receipt.")
    # Reconstruct the active file, including the reviewed connections. Only the
    # I/O definitions and signal locations come from the earlier observed program.
    image = valve.reconstruct(native, intent)
    graph = intent["compilation"]
    if "prior_parallel" in graph:
        # Reconstructed from this unit's pre-change capture. This is a selector
        # model, not a claim that the paired shadow was installed on the unit.
        source = {
            "identity": intent["identity"],
            "target": intent["target"],
            "compilation": graph["paired_observation"],
        }
    else:
        source = native.storage.receipt(graph["observation"]["receipt_id"])["intent"]
    # Canonical JSON sorts receipt keys. Rebuild the wire order so the two
    # countdown reads still bracket the measured signals on a reopened receipt.
    ordered = readback.selection(image, source["compilation"])["control"]
    if (
        source["identity"] != intent["identity"]
        or source["target"] != intent["target"]
        or graph["controls_outputs"] is not True
        or graph["points"] != source["compilation"]["points"]
        or (
            "response_change" not in graph
            and response_for(graph) != response_for(source["compilation"])
        )
        or graph["selectors"] != ordered
        or graph["selectors"]["actual_valve"] != [graph["points"]["valve"], 85]
    ):
        raise ValueError("The connected valve no longer uses the reviewed signals.")
    if options.include_permission_inputs:
        ordered = permission_selection(image, source["compilation"], ordered)
    return record, source, ordered


def _air_lockout_reason(row, heat_proof=None):
    if heat_proof in ("fan-command", "fan-status"):
        actual, converted = readback.fan_pair(heat_proof)
        if row[actual] != row[converted]:
            return "fan_conversion_mismatch"
        return "fan_command_off" if heat_proof == "fan-command" else "fan_current_missing"
    """Classify an isolated, settled shutdown without inferring physical air delivery."""
    if "fan_command" in row:
        if row["fan_command"] != row["fan_requested"] or row["fan_contact"] != row["fan_proven"]:
            return "fan_conversion_mismatch"
        if row["fan_command"] != row["fan_contact"]:
            return "fan_current_missing" if row["fan_command"] else "fan_current_unexpected"
    return "primary_flow_below_threshold"


def permission_evidence(rows, settled, pending, heat_proof=None):
    """Count isolated lockouts only with the original enable still on."""
    evidence = {
        "heating_disabled": 0,
        "flow_lockout": 0,
        "air_lockout_indices": {
            "primary_flow_below_threshold": [],
            **({"fan_command_off": []} if heat_proof == "fan-command" else {}),
            "fan_current_missing": [],
            "fan_current_unexpected": [],
            "fan_conversion_mismatch": [],
        },
        "temperature_lockout": 0,
        "combined_lockout": 0,
        "inconsistent_reads": [],
    }
    for i in sorted(settled + pending):
        row = rows[i]
        enabled, flow, temp = row["heat_enable"], row["flow_proof"], row["temperature_proof"]
        coil_air = (
            readback.selected_proof(row, heat_proof)
            if heat_proof
            else readback.fan_permits(row)
            if "fan_command" in row
            else flow
        )
        measured = (
            readback.selected_proof(row, heat_proof)
            if heat_proof in ("inline-flow", "inline-unused-fan")
            else row["ready"] and row["mean"] >= row["threshold"]
        )
        if (
            row["permit"] != (enabled and coil_air and temp)
            or flow != measured
            or (temp and row["duct"] >= row["limit"])
        ):
            evidence["inconsistent_reads"].append(i)
        elif i in pending:
            # Permit logic is checked immediately. Wait for the output scan
            # before counting proof of an actual shutdown.
            continue
        elif not enabled:
            evidence["heating_disabled"] += 1
        elif not row["ready"] or row["actual_valve"] > 0.1 or row["proposed_valve"] > 0.01:
            continue
        elif not coil_air and not temp:
            evidence["combined_lockout"] += 1
        elif not coil_air:
            evidence["flow_lockout"] += 1
            evidence["air_lockout_indices"][_air_lockout_reason(row, heat_proof)].append(i)
        elif not temp and row["duct"] >= row["limit"]:
            evidence["temperature_lockout"] += 1
    return evidence


def discharge_observation(rows):
    """Separate the measured air temperature from the controller command check."""
    paired = [i for i, row in enumerate(rows) if readback.same_countdown(row, connected=True)]
    above = [i for i in paired if rows[i]["duct"] > rows[i]["limit"]]
    transitioning = [
        i for i, row in enumerate(rows) if i not in paired and row["duct"] > row["limit"]
    ]
    active = sum(rows[i]["actual_valve"] > 0.01 for i in paired)
    status = "within-limit-while-sampled"
    if above:
        status = "above-limit"
    elif not paired or transitioning:
        status = "inconclusive"
    elif not active:
        status = "no-opening-observed"
    return {
        "status": status,
        "paired_reads": len(paired),
        "positive_command_reads": active,
        "peak_f": max((rows[i]["duct"] for i in paired), default=None),
        "above_limit_indices": above,
        "unpaired_high_indices": transitioning,
        "maximum_excess_f": max((rows[i]["duct"] - rows[i]["limit"] for i in above), default=0),
        "zero_command_above_limit": sum(abs(rows[i]["actual_valve"]) <= 0.01 for i in above),
        "physical_position_verified": False,
    }


def compare(rows, selectors, missed, *, response=STANDARD, expected_settings=None, heat_proof=None):
    """Separate loop demand, limiter output and the output object's present value."""
    permissions = PERMISSIONS.intersection(selectors)
    if permissions and permissions != PERMISSIONS:
        raise ValueError("The complete set of heating permission inputs is required.")
    protection = readback.compare_control(
        rows,
        selectors,
        missed=missed,
        connected=True,
        response=response,
        expected_settings=expected_settings,
        heat_proof=heat_proof,
    )
    gaps = reads.gaps(rows, missed, 160)
    settled = []
    changing = []
    wrong = []
    pending = []
    previous = None
    since = None
    unsettled = False
    for index, row in enumerate(rows):
        if index in gaps:
            previous = None
            unsettled = True
        if not readback.same_countdown(row, connected=True):
            changing.append(index)
            continue
        desired = row["proposed_valve"]
        if previous is None or abs(desired - previous) > 0.01:
            since = row["received"]
            previous = desired
        # Allow the scan that publishes the output to follow the scan that computes it.
        # Never credit a changing or unobserved interval as a matching command.
        if row["requested"] - since < 2:
            pending.append(index)
            unsettled = True
            continue
        unsettled = False
        settled.append(index)
        if abs(row["actual_valve"] - desired) > 0.1:
            wrong.append(index)
    checks = permission_evidence(rows, settled, pending, heat_proof) if permissions else None
    status = protection["status"]
    if wrong or (checks and checks["inconsistent_reads"]):
        status = "mismatch"
    elif status == "matched" and (unsettled or len(settled) < 30 or protection["unfilled_reads"]):
        status = "inconclusive"
    return {
        "status": status,
        "protection": protection,
        **(
            {"expected_settings": expected_settings.model_dump()}
            if expected_settings is not None
            else {}
        ),
        "discharge_observation": discharge_observation(rows),
        **({"permissions": checks} if checks else {}),
        "settled_reads": len(settled),
        "changing_reads": changing,
        "settling_reads": pending,
        "awaiting_settled_command": unsettled,
        "command_mismatches": wrong,
        "low_flow_with_demand": sum(
            rows[i]["ready"] and rows[i]["mean"] < rows[i]["threshold"] and rows[i]["demand"] > 0
            for i in settled
        ),
        "settled_ranges": {
            k: [min(rows[i][k] for i in settled), max(rows[i][k] for i in settled)]
            for k in ("mean", "duct", "demand", "proposed_valve", "actual_valve")
            if settled
        },
        "physical_position_verified": False,
    }


async def observe(native, options):
    async with native.operation(options.operation_id, "observe-running-heating-command"):
        native.available(options)
        record, source, selection = reviewed(native, options)
        intent = record["intent"]
        attempt = log.begin(native.storage, intent["id"])
        lost, recovery, missed = [], [], []
        async with native.path._path(options) as session:
            PropertyEvidence.pin(session, options.router)

            async def station(phase):
                # The same bounded budget covers both station checks. Leave
                # File reads and timed control polls on their own budgets.
                with (
                    preflight.scope(session, phase, lost),
                    observation.identity_budget(session, source, "controller-time", missed=lost),
                ):
                    return await readback.identity(native, session, source)

            native.phase("verify-connected-valve")
            restart = await station("valve observation opening station check")
            limit = int(
                await native.path._read(session, options.device, "max-apdu-length-accepted")
            )
            if not 480 <= limit <= 65535:
                raise ValueError("Insufficient read size for heating valve verification.")
            await observation.compare_file(native, session, intent, limit, recovery, grouped=True)
            native.phase("observe-running-heating-command")
            started = utc()
            assess = readback.assessment(intent["compilation"], compare)
            if options.expected_settings is not None:
                assess = partial(assess, expected_settings=options.expected_settings)
            rows = await readback.control_trace(
                native, session, selection, missed=missed, assess=assess
            )
            finished = utc()
            if options.include_network_inputs:
                native.phase("check-valve-network-inputs")
                inputs = await handoff.observe_grouped_inputs(
                    native, session, intent, "valve_request"
                )
            native.phase("verify-valve-after-observation")
            await observation.compare_file(native, session, intent, limit, recovery, grouped=True)
            closing = await station("valve observation closing station check")
            if closing != restart or native.storage.receipt(intent["id"]) != record:
                raise ValueError("The connected program restarted or its receipt changed.")
            native.path._guard(session)
        evidence = {
            "profile": PROFILE,
            "receipt_id": intent["id"],
            "identity": intent["identity"],
            "target": intent["target"],
            "native_sha256": intent["native_payload_sha256"],
            "last_restore_time": restart,
            "read_only": True,
            "authorizes_transfer": False,
            "started_at": started,
            "finished_at": finished,
            "selectors": selection,
            "control": rows,
            "missed_identity_reads": lost,
            "file_read_recovery": recovery,
            "missed_control_polls": missed,
            "comparison": assess(rows, selection, missed),
            **response_for(intent["compilation"]).fields(),
        }
        if options.include_network_inputs:
            evidence["network_inputs"] = inputs
        proof = {**evidence, "evidence_sha256": seal(evidence)}
        log.finish(native.storage, attempt, proof)
        return proof
