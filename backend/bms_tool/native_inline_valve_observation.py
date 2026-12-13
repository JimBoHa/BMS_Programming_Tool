"""Compare running valve commands with the connected inline limiter. No commands or transfers."""

from pydantic import Field

from . import native_inline_grouped_readback as readback
from . import native_inline_grouped_valve as valve
from . import native_observation_reads as reads
from . import native_window_log as log
from . import native_window_observation as observation
from .application_store import utc
from .device_details import DeviceDetailsRequest
from .moi_identity import seal
from .native_snapshot_restore import Identifier
from .property_evidence import PropertyEvidence

PROFILE = "native-inline-valve-command/1"


class ValveObservation(DeviceDetailsRequest):
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    receipt_id: Identifier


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
    # Reconstruct the active file, including the two changed connections. Only the
    # I/O definitions and signal locations come from the earlier observed program.
    image = valve.reconstruct(native, intent)
    graph = intent["compilation"]
    source = native.storage.receipt(graph["observation"]["receipt_id"])["intent"]
    # Canonical JSON sorts receipt keys. Rebuild the wire order so the two
    # countdown reads still bracket the measured signals on a reopened receipt.
    ordered = readback.selection(image, source["compilation"])["control"]
    if (
        source["identity"] != intent["identity"]
        or source["target"] != intent["target"]
        or graph["controls_outputs"] is not True
        or graph["points"] != source["compilation"]["points"]
        or graph["selectors"] != ordered
        or graph["selectors"]["actual_valve"] != [graph["points"]["valve"], 85]
    ):
        raise ValueError("The connected valve no longer uses the reviewed signals.")
    return record, source, ordered


def compare(rows, selectors, missed):
    """Report upstream demand, limiter output and the output object's present value separately."""
    protection = readback.compare_control(rows, selectors, missed=missed)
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
        if row["clock"] != row["closing_clock"] or row["received"] - row["requested"] >= 1:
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
    status = protection["status"]
    if wrong:
        status = "mismatch"
    elif status == "matched" and (unsettled or len(settled) < 30 or protection["unfilled_reads"]):
        status = "inconclusive"
    return {
        "status": status,
        "protection": protection,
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

            async def station():
                with observation.identity_budget(session, source, "controller-time", missed=lost):
                    return await readback.identity(native, session, source)

            native.phase("verify-connected-valve")
            restart = await station()
            limit = int(
                await native.path._read(session, options.device, "max-apdu-length-accepted")
            )
            if not 480 <= limit <= 65535:
                raise ValueError("Insufficient read size for heating valve verification.")
            await observation.compare_file(native, session, intent, limit, recovery, grouped=True)
            native.phase("observe-running-heating-command")
            started = utc()
            rows = await readback.control_trace(
                native, session, selection, missed=missed, assess=compare
            )
            finished = utc()
            native.phase("verify-valve-after-observation")
            await observation.compare_file(native, session, intent, limit, recovery, grouped=True)
            if await station() != restart or native.storage.receipt(intent["id"]) != record:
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
            "comparison": compare(rows, selection, missed),
        }
        proof = {**evidence, "evidence_sha256": seal(evidence)}
        log.finish(native.storage, attempt, proof)
        return proof
