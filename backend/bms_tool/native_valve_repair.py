"""Restore only the sealed calculation when its own return was interrupted.

Both incomplete transfers remain in the same receipt. A fresh review needs
Download Required and the exact partial original on the controller. An
unanswered write, by itself, cannot authorize another action.
"""

import copy
import re
from datetime import UTC, datetime, timedelta

from pydantic import Field, StrictBool

from . import native_failed_start_return as failed
from . import native_interrupted_restore as partial
from . import native_monitor_return as recovery
from . import native_valve_return as returned
from .application_files import REPAIR_BLOCK_PAUSE
from .application_store import utc
from .moi_identity import seal, sha
from .native_recovered_checkpoint import _ack
from .property_evidence import PropertyEvidence

PROFILE = "native-valve-original-repair/1"
EVENT = "valve-original-repair-intent"
PREFIX = "valve-repair-"


class Review(failed.Review):
    expected_firmware: str = Field(min_length=1, max_length=128)


class Apply(failed.Apply):
    interrupted_return_confirmed: StrictBool


def interrupted(events, marker, payload):
    """Allow only a nonempty partial file, with the final block present or absent."""
    chunk = marker["chunk"]
    if (
        type(chunk) is not int
        or not 32 <= chunk <= 384
        or len(events) < 6
        or [e["stage"] for e in events[2:4]]
        != ["failed-start-restore-preparation-start", "failed-start-restore-preparation-finished"]
        or events[-1]["stage"] != "failed-start-return-incomplete"
        or events[-1]["detail"].get("readback_required") is not True
        or events[-1]["detail"].get("error") != "TimeoutError"
    ):
        raise ValueError("No timed-out partial return awaiting an exact file check.")
    _ack(events, 0, "start-restore", marker["target"], "failed-start-")
    sent = 0
    for event in events[4:-1]:
        block = event["detail"]
        data = payload[sent : sent + chunk]
        if (
            event["stage"] != "failed-start-dispatch-application-block"
            or not data
            or type(block.get("invoke_id")) is not int
            or not 0 <= block["invoke_id"] <= 255
            or block.get("service") != 7
            or block.get("file") != 3
            or type(block.get("offset")) is not int
            or block["offset"] != sent
            or block.get("bytes") != len(data)
            or block.get("payload_sha256") != sha(data)
        ):
            raise ValueError("The interrupted return differs from the original file.")
        sent += len(data)
    sizes = {sent, events[-2]["detail"]["offset"]} - {0, len(payload)}
    if not sizes:
        raise ValueError("No nonempty original prefix can be verified.")
    return sizes


def binding(record, payload, marker, events, size):
    if type(size) is not int or size not in interrupted(events, marker, payload):
        raise ValueError("The partial original file length is inconsistent.")
    return {
        "profile": PROFILE,
        "event": EVENT,
        "receipt_id": record["intent"]["id"],
        "identity": marker["identity"],
        "target": marker["target"],
        "intent_sha256": marker["intent_sha256"],
        "original_capture_id": marker["original_capture_id"],
        "original_evidence_sha256": marker["original_evidence_sha256"],
        "last_event_sha256": seal(events[-1]),
        "previous_return_sha256": seal(marker),
        "partial_bytes": size,
        "partial_sha256": sha(payload[:size]),
        "payload_bytes": len(payload),
        "payload_sha256": sha(payload),
        "native_payload_sha256": marker["native_payload_sha256"],
        "chunk": marker["chunk"],
        "block_pause_seconds": REPAIR_BLOCK_PAUSE,
        "all_block_acks_required": True,
    }


def completed_dispatch(record, payload, marker, events):
    """Preserve the first return and require independent evidence for the next one."""
    indexes = [i for i, e in enumerate(events) if e["stage"] == EVENT]
    if len(indexes) != 1:
        raise ValueError("Expected one confirmed original repair.")
    i = indexes[0]
    body = events[i]["detail"]
    expected = binding(record, payload, marker, events[:i], body.get("partial_bytes"))
    if (
        seal({k: body.get(k) for k in expected}) != seal(expected)
        or body.get("application_transfer_confirmed") is not True
        or body.get("original_return_confirmed") is not True
        or body.get("interrupted_return_confirmed") is not True
        or not re.fullmatch(r"[0-9a-f]{64}", body.get("review_sha256", ""))
        or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", body.get("operation_id", ""))
    ):
        raise ValueError("The repair does not match the confirmed original.")
    return body, events[i + 1 :]


def selected(native, options):
    record = native.storage.receipt(options.receipt_id)
    intent = record["intent"]
    if (
        not record["pending"]
        or record.get("latest_readback")
        or native.has_other_pending(options.receipt_id)
        or intent["id"] != options.receipt_id
        or intent["target"] != native.target(options)
        or intent["identity"]["device"] != options.device
        or intent["identity"]["firmware-revision"] != options.expected_firmware
        or intent["connector_config"] != native.bacnet.config
        or intent["compilation"].get("parallel_fan") is not True
        or intent["compilation"].get("controls_outputs") is not True
    ):
        raise ValueError("Select the exact pending valve return and its original firmware.")
    native.instances._available(intent["target"], returning_monitor=options.receipt_id)
    native.instances._endpoint(options, native.bacnet.require())
    payload, marker, events = returned.original_dispatch(native, record)
    sizes = interrupted(events, marker, payload)
    return record, payload, marker, events, sizes


async def preflight(native, options, session):
    record, payload, marker, events, sizes = selected(native, options)
    intent = record["intent"]
    chunk = marker["chunk"]
    guard = PropertyEvidence(native.path).guard
    guard(session)
    staged = await partial.read_prefix(native, options, session, intent, payload, chunk, sizes)
    limit = int(await native.path._read(session, options.device, "max-apdu-length-accepted"))
    if not 480 <= limit <= 65535 or chunk > limit - 64:
        raise ValueError("The original transfer size is no longer supported.")
    if len(payload) > marker["minimum_capacity"]:
        raise ValueError("The retained application exceeds the reviewed capacity.")
    guard(session)
    if native.storage.receipt(intent["id"]) != record:
        raise ValueError("The return receipt changed during inspection.")
    return intent, payload, binding(record, payload, marker, events, len(staged))


async def review(native, options):
    from .native_applications import PLAN_SECONDS, backup_effects

    async with native.operation(options.operation_id, "review-valve-original-repair"):
        native.storage.require_capture_capacity()
        app, config = native.bacnet.require(), copy.deepcopy(native.bacnet.config)
        async with native.path._path(options) as session:
            PropertyEvidence.pin(session, options.router)
            _, _, body = await preflight(native, options, session)
        body.update(
            created_at=utc(),
            expires_at=(datetime.now(UTC) + timedelta(seconds=PLAN_SECONDS)).isoformat(),
            backup_effects=backup_effects(),
            can_apply=True,
            scope="Install only the original calculation from byte zero after a verified incomplete return. The controller restarts. Confirm commands and physical response separately.",
        )
        return native.retain_plan(body, options, app, config)


async def apply(native, request):
    plan = native.plans.pop(request.token, None)
    if (
        not plan
        or plan["body"].get("profile") != PROFILE
        or request.review_sha256 != plan["digest"]
        or not isinstance(plan["options"], Review)
        or not request.application_transfer_confirmed
        or not request.original_return_confirmed
        or not request.interrupted_return_confirmed
    ):
        raise ValueError("Confirm the interrupted return and exact original repair once.")
    options, body = plan["options"], plan["body"]
    rid = options.receipt_id
    async with native.operation(request.operation_id, "apply-valve-original-repair"):
        recovery.current_plan(native, plan)
        async with native.path._path(options) as session:
            PropertyEvidence.pin(session, options.router)
            intent, payload, fresh = await preflight(native, options, session)
            if (
                any(body[k] != v for k, v in fresh.items())
                or selected(native, options)[1] != payload
            ):
                raise ValueError("The interrupted return changed since review.")
            native.storage.require_capture_capacity()
            recovery.current_plan(native, plan)
            native.storage.event(
                rid,
                EVENT,
                {
                    **fresh,
                    "operation_id": request.operation_id,
                    "review_sha256": plan["digest"],
                    "original_return_confirmed": True,
                    "interrupted_return_confirmed": True,
                    "application_transfer_confirmed": True,
                },
            )

            def before(stage, detail):
                def dispatch(packet):
                    PropertyEvidence(native.path).guard(session)
                    if stage == "dispatch-start-restore":
                        recovery.current_plan(native, plan)
                    native.storage.event(
                        rid,
                        PREFIX + stage,
                        {**detail, "invoke_id": packet.apduInvokeID, "service": packet.apduService},
                    )

                return dispatch

            try:
                await native.dispatch_reviewed_image(
                    session, rid, payload, body["chunk"], before, prefix=PREFIX, paced=True
                )
                ready = await native.wait_for_restore_readiness(session, intent)
                if not ready["ready"]:
                    raise ValueError("The original application's restart is unconfirmed.")
                result = await native.verify(
                    session, intent, recover_missing_file_reply=True, max_extra_file_reads=3
                )
                if (
                    result["status"] != "recovered_original"
                    or result.get("native_sha256") != fresh["native_payload_sha256"]
                    or result.get("operational") is not True
                    or result.get("proposed_change_verified") is not False
                ):
                    raise ValueError("Verify the pending recovery by readback.")
            except (ValueError, TimeoutError, OSError) as exc:
                native.storage.event(
                    rid,
                    PREFIX + "return-incomplete",
                    {"error": (str(exc) or type(exc).__name__)[:384], "readback_required": True},
                )
                return native.storage.receipt(rid)
            return native.storage.resolve(rid, result)
