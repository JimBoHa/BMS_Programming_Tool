"""Recover one interrupted historical File 3 restore with the identical reviewed bytes."""

import copy
from datetime import UTC, datetime, timedelta

from bacpypes3.basetypes import DeviceStatus
from pydantic import Field, StrictBool

from . import native_snapshot_restore as snapshot
from .application_store import read_private, utc
from .device_details import DeviceDetailsRequest
from .models import StrictModel
from .moi_identity import seal, sha
from .native_monitor_return import current_plan
from .property_evidence import PropertyEvidence

PROFILE = "native-interrupted-snapshot-recovery/1"
PREFIX = "interrupted-"
LIFETIME = 300


class Review(DeviceDetailsRequest):
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    receipt_id: snapshot.Identifier


class Apply(StrictModel):
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{32}$")
    review_sha256: snapshot.Hash
    identical_restart_confirmed: StrictBool
    application_transfer_confirmed: StrictBool


def interrupted(native, options):
    """Fail closed unless a complete, ordered journal ends during the File write."""
    return interrupted_record(native, options, native.storage.receipt(options.receipt_id))


def interrupted_record(native, options, record):
    """Validate the original interrupted operation, including its retained prefix."""
    rid = options.receipt_id
    intent, result, events = record["intent"], record["result"] or {}, record["events"]
    if (
        not record["pending"]
        or native.has_other_pending(rid)
        or intent["id"] != rid
        or intent["change_kind"] != "application-restore"
        or intent["operation_profile"] != snapshot.PROFILE
        or intent.get("historical_application_confirmed") is not True
        or intent.get("application_transfer_confirmed") is not True
        or intent["target"] != native.target(options)
        or intent["identity"]["device"] != options.device
        or intent["connector_config"] != native.bacnet.config
        or result.get("receipt_id") != rid
        or result.get("intent_sha256") != intent["evidence_sha256"]
        or result.get("status") != "unknown"
        or result.get("protocol_accepted") is not False
        or result.get("may_have_applied") is not True
    ):
        raise ValueError("Only a pending historical restore interrupted during File 3 qualifies.")
    native.instances._available(intent["target"], returning_monitor=rid)
    native.instances._endpoint(options, native.bacnet.require())
    payload = snapshot.reconstruct_intent(native.storage, intent)
    chunk, sizes = prefix_layout(native, intent, events, payload)
    return intent, seal(events[-1]), payload, chunk, sizes


def prefix_layout(native, intent, events, payload):
    """Reconstruct the two possible final offsets from an interrupted serial journal."""
    rid = intent["id"]
    if (
        len(events) < 5
        or any(e["receipt_id"] != rid for e in events)
        or [e["stage"] for e in events[:4]]
        != [
            "dispatch-start-restore",
            "ack-start-restore",
            "restore-preparation-start",
            "restore-preparation-finished",
        ]
        or any(e["stage"] != "dispatch-application-block" for e in events[4:])
    ):
        raise ValueError("Only a transfer interrupted during a File 3 block qualifies.")
    retained = native.storage.capture_folder(intent["backup_id"]) / "reviewed-application.bin"
    if sha(payload) != intent["payload_sha256"] or read_private(retained, len(payload)) != payload:
        raise ValueError("The exact retained payload changed.")
    chunk = events[4]["detail"].get("bytes")
    if type(chunk) is not int or not 32 <= chunk <= 384:
        raise ValueError("Invalid interrupted block size.")
    sent = 0
    gap = False
    for index, event in enumerate(events[4:], start=4):
        block = event["detail"]
        if "absent_block_readback" in block:
            from .native_valve_prefix import check_gap

            if gap or index < 6 or any("previous_block_readback" in e["detail"] for e in events):
                raise ValueError("Multiple block exceptions in an interrupted transfer.")
            sent = check_gap(native, intent, events[index - 1], block, payload, sent, chunk)
            gap = True
        data = payload[sent : sent + chunk]
        if (
            not data
            or block.get("file") != 3
            or block.get("service") != 7
            or block.get("offset") != sent
            or block.get("bytes") != len(data)
            or block.get("payload_sha256") != sha(data)
        ):
            raise ValueError("The dispatched File 3 prefix is inconsistent.")
        sent += len(data)
    # Only the final dispatched request can have an unknown outcome.
    sizes = {sent, events[-1]["detail"]["offset"]} - {0, len(payload)}
    if not sizes:
        raise ValueError("No provable nonempty partial prefix.")
    return chunk, sizes


async def read_prefix(native, options, session, intent, payload, chunk, sizes):
    async def check():
        actual = await native.instances._identity(session, "device,4194303")
        if actual != intent["identity"]:
            raise ValueError("Recovery controller identity changed.")
        state = await native.path._read(session, options.device, "system-status")
        if int(state) != DeviceStatus.downloadRequired:
            raise ValueError("Recovery requires Download Required, outside any active transfer.")
        length = int(await native.path._read(session, "file,3", "file-size"))
        if length not in sizes:
            raise ValueError("The partial File 3 length disagrees with the dispatch record.")
        return length

    size = await check()
    observed = await native.files.read(session, 3, chunk=chunk)
    if len(observed) != size or observed != payload[:size] or await check() != size:
        raise ValueError("Live File 3 must exactly match the interrupted prefix throughout.")
    return observed


async def bind(native, options, session):
    intent, tip, payload, chunk, sizes = interrupted(native, options)
    observed = await read_prefix(native, options, session, intent, payload, chunk, sizes)
    if interrupted(native, options)[1] != tip:
        raise ValueError("The interruption changed during inspection.")
    native.path._guard(session)
    return recovery_binding(intent, tip, payload, observed)


def recovery_binding(intent, tip, payload, observed):
    return {
        "profile": PROFILE,
        "receipt_id": intent["id"],
        "last_event_sha256": tip,
        "intent_sha256": intent["evidence_sha256"],
        "target": intent["target"],
        "identity": intent["identity"],
        "backup_id": intent["backup_id"],
        "source_id": intent["restore_source"]["request"]["restore_capture_id"],
        "partial_bytes": len(observed),
        "partial_sha256": sha(observed),
        "payload_bytes": len(payload),
        "payload_sha256": sha(payload),
        "system_status": "download-required",
        "restart_at": 0,
    }


async def review(native, options):
    async with native.operation(options.operation_id, "review-interrupted-restore"):
        app, config = native.bacnet.require(), copy.deepcopy(native.bacnet.config)
        async with native.path._path(options) as session:
            PropertyEvidence.pin(session, options.router)
            body = await bind(native, options, session)
        body.update(
            created_at=utc(),
            expires_at=(datetime.now(UTC) + timedelta(seconds=LIFETIME)).isoformat(),
            scope="One new restore from byte zero of the identical historical application. "
            "Restarts control and can clear incoming commands. No partial commit or auto retry.",
            can_apply=True,
        )
        return native.retain_plan(body, options, app, config, lifetime=LIFETIME)


async def apply(native, request):
    plan = native.plans.pop(request.token, None)
    if (
        not plan
        or not isinstance(plan["options"], Review)
        or plan["body"].get("profile") != PROFILE
        or request.review_sha256 != plan["digest"]
        or not request.identical_restart_confirmed
        or not request.application_transfer_confirmed
    ):
        raise ValueError("Confirm a fresh identical recovery review.")
    options, body = plan["options"], plan["body"]
    rid = options.receipt_id
    async with native.operation(request.operation_id, "apply-interrupted-restore"):
        current_plan(native, plan)
        native.storage.require_capture_capacity()
        async with native.path._path(options) as session:
            PropertyEvidence.pin(session, options.router)
            fresh = await bind(native, options, session)
            if any(body[k] != value for k, value in fresh.items()):
                raise ValueError("Interrupted restore evidence changed since review.")
            intent, tip, payload, chunk, _ = interrupted(native, options)
            if tip != body["last_event_sha256"]:
                raise ValueError("The interruption changed before dispatch.")
            current_plan(native, plan)
            native.path._guard(session)
            native.storage.event(
                rid,
                PREFIX + "recovery-intent",
                {
                    **fresh,
                    "operation_id": request.operation_id,
                    "review_sha256": plan["digest"],
                    "identical_restart_confirmed": True,
                    "application_transfer_confirmed": True,
                },
            )

            def before(stage, detail):
                def dispatch(packet):
                    PropertyEvidence(native.path).guard(session)
                    native.storage.event(
                        rid,
                        PREFIX + stage,
                        {
                            **detail,
                            "invoke_id": packet.apduInvokeID,
                            "service": packet.apduService,
                        },
                    )

                return dispatch

            try:
                await native.dispatch_reviewed_image(
                    session, rid, payload, chunk, before, prefix=PREFIX
                )
                ready = await native.wait_for_restore_readiness(session, intent)
                if not ready["ready"]:
                    raise ValueError("Recovery startup unconfirmed. Read back the receipt.")
                result = await native.verify(session, intent)
            except (ValueError, TimeoutError, OSError) as exc:
                native.storage.event(
                    rid,
                    PREFIX + "incomplete",
                    {"error": (str(exc) or type(exc).__name__)[:512], "readback_required": True},
                )
                return native.storage.receipt(rid)
            return native.storage.resolve(rid, result)
