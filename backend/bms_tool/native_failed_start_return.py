"""Recover the verified original of an acknowledged inline trial that failed to start."""

import copy
from datetime import UTC, datetime, timedelta

from pydantic import Field, StrictBool

from . import native_empty_valve_start as empty_start
from . import native_interrupted_restore as partial
from . import native_monitor_return as recovery
from .application_store import private_write, utc
from .device_details import DeviceDetailsRequest
from .models import StrictModel
from .moi_identity import MoiIdentity, seal, sha
from .native_application_start_failure import inspect_failed_start, retained_fx
from .native_snapshot_restore import Hash, Identifier
from .property_evidence import PropertyEvidence

PROFILE = "native-inline-failed-start-return/1"
EVENT = "failed-start-return-intent"
INTERRUPTED = "interrupted-trial-return-intent"


class Review(DeviceDetailsRequest):
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    receipt_id: Identifier


class Apply(StrictModel):
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{32}$")
    review_sha256: Hash
    original_return_confirmed: StrictBool
    application_transfer_confirmed: StrictBool


def selected(native, options):
    from .native_applications import INLINE_OPERATIONS

    record = native.storage.receipt(options.receipt_id)
    intent = record["intent"]
    result = record["result"] or {}
    observation = record.get("latest_readback") or {}
    start = observation.get("application_start") or {}
    events = record["events"]
    task = INLINE_OPERATIONS.get(intent["change_kind"])
    lost_block = result.get("protocol_accepted") is False
    if (
        not record["pending"]
        or intent["id"] != options.receipt_id
        or native.has_other_pending(intent["id"])
        or task is None
        or intent["operation_profile"] != task.PROFILE
        or intent.get(task.CONFIRMATION) is not True
        or intent.get("application_transfer_confirmed") is not True
        or intent["identity"]["device"] != options.device
        or intent["target"] != native.target(options)
        or intent["connector_config"] != native.bacnet.config
        or result.get("status") != "unknown"
        or result.get("may_have_applied") is not True
        or result.get("intent_sha256") != intent["evidence_sha256"]
        or result.get("receipt_id") != intent["id"]
        or not events
        or events[-1]["receipt_id"] != intent["id"]
        or any(e["stage"] in (EVENT, recovery.EVENT, INTERRUPTED) for e in events)
    ):
        raise ValueError("Select the original unresolved inline transfer with no return attempt.")
    if lost_block:
        if events[-1]["stage"] == "dispatch-start-restore":
            empty_start.validate(intent, events)
        elif events[-1]["stage"] != "dispatch-application-block":
            raise ValueError("Only an interrupted File 3 block qualifies for a partial return.")
        start = None
    elif (
        result.get("protocol_accepted") is not True
        or observation.get("status") != "unknown"
        or observation.get("read_only") is not True
        or start.get("status") != "image_present_application_not_running"
        or start.get("original_capture_id") != intent["backup_id"]
        or start.get("read_only") is not True
        or start.get("image_sha256") != intent["payload_sha256"]
        or not start.get("last_restore_time")
        or events[-1]["stage"] != "readback"
        or events[-1]["detail"] != observation
        or any(
            sum(e["stage"] == stage for e in events) != 1
            for stage in ("application-file-acknowledged", "ack-end-restore")
        )
    ):
        raise ValueError(
            "Select the pending verified failed start at its exact station with no earlier return."
        )
    native.instances._available(intent["target"], returning_monitor=intent["id"])
    native.instances._endpoint(options, native.bacnet.require())
    return intent, task, seal(events[-1]), start


async def preflight(native, session, options):
    intent, task, tip, previous = selected(native, options)
    candidate = task.reconstruct(native, intent)
    payload, original = recovery.original(native, intent)
    if (
        not candidate
        or sha(candidate) != intent["payload_sha256"]
        or sha(MoiIdentity(candidate).data) != intent["native_payload_sha256"]
        or sha(MoiIdentity(payload).data) == intent["native_payload_sha256"]
        or (
            previous is not None
            and (
                sha(payload) != previous["original_export_sha256"]
                or previous["compared_bytes"] != len(candidate)
            )
        )
    ):
        raise ValueError("The failed drawing or its original export changed.")
    empty = await native.instances._identity(session, "device,4194303")
    if previous is not None and previous.get("retained_disabled_fx") is True:
        if not retained_fx(intent, empty):
            raise ValueError("The failed FX observation no longer has the original identity.")
    elif previous is not None and empty != {
        **intent["identity"],
        "device": "device,1",
        "object-name": "No Application",
        "application-software-version": "",
    }:
        raise ValueError("The exact failed-start identity is no longer present.")
    limit = int(await native.path._read(session, empty["device"], "max-apdu-length-accepted"))
    if not 480 <= limit <= 65535:
        raise ValueError("Unsupported transfer size for recovery.")
    if previous is None:
        if empty != intent["identity"]:
            raise ValueError("The interrupted station identity changed.")
        events = native.storage.receipt(intent["id"])["events"]
        if events[-1]["stage"] == "dispatch-start-restore":
            empty_start.retained(native, intent, candidate)
            await empty_start.verify(native, session, intent, events)
            proof = empty_start.evidence(intent, events, original, payload)
        else:
            chunk, sizes = partial.prefix_layout(native, intent, events, candidate)
            data = await partial.read_prefix(
                native, options, session, intent, candidate, chunk, sizes
            )
            proof = {
                "status": "interrupted_inline_prefix",
                "compared_bytes": len(data),
                "prefix_sha256": sha(data),
                "image_sha256": intent["payload_sha256"],
                "original_export_sha256": sha(payload),
                "original_snapshot_sha256": original["request"]["restore_snapshot_sha256"],
            }
        # The reviewed trial's previously checked size is a lower bound on capacity.
        size = len(candidate)
    else:
        size = int(await native.path._read(session, "file,3", "file-size"))
        native.phase("compare-acknowledged-failed-image")
        proof = await inspect_failed_start(native, session, intent, empty, candidate)
    if (
        (previous is not None and proof != previous)
        or selected(native, options)[2] != tip
        or proof["original_snapshot_sha256"] != original["request"]["restore_snapshot_sha256"]
        or task.reconstruct(native, intent) != candidate
        or recovery.original(native, intent)[0] != payload
    ):
        raise ValueError(
            "The failed image, restore time or retained receipt changed. Read back again."
        )
    # A shorter trial establishes only a lower bound. File size during
    # recovery describes the failed image, not the available storage.
    extra = {}
    if len(payload) > size or proof.get("status") == empty_start.STATUS:
        capacity = await native.check_application_capacity(session, payload)
        if await native.instances._identity(session, "device,4194303") != empty:
            raise ValueError("Controller identity changed during the recovery capacity read.")
        extra["capacity_check"] = {"prior_bound": size, "reported_bytes": capacity}
        size = capacity
    if proof.get("status") == empty_start.STATUS:
        await empty_start.verify(native, session, intent, events)
        if selected(native, options)[2] != tip:
            raise ValueError("The empty start changed during verification.")
    return (
        intent,
        payload,
        {
            **extra,
            "profile": PROFILE,
            "receipt_id": intent["id"],
            "target": intent["target"],
            "identity": intent["identity"],
            "failed_identity": empty,
            "failed_start": proof,
            "last_event_sha256": tip,
            "intent_sha256": intent["evidence_sha256"],
            "original_capture_id": intent["backup_id"],
            "original_evidence_sha256": original["evidence_sha256"],
            "payload_sha256": sha(payload),
            "native_payload_sha256": sha(MoiIdentity(payload).data),
            "payload_bytes": len(payload),
            "minimum_capacity": size,
            "event": INTERRUPTED if previous is None else EVENT,
            "chunk": min(384, limit - 64),
        },
    )


async def review(native, options):
    from .native_applications import PLAN_SECONDS, backup_effects

    async with native.operation(options.operation_id, "review-failed-start-return"):
        selected(native, options)
        native.storage.require_capture_capacity()
        app, config = native.bacnet.require(), copy.deepcopy(native.bacnet.config)
        async with native.path._path(options) as session:
            PropertyEvidence.pin(session, options.router)
            _, _, body = await preflight(native, session, options)
            native.path._guard(session)
        body.update(
            created_at=utc(),
            expires_at=(datetime.now(UTC) + timedelta(seconds=PLAN_SECONDS)).isoformat(),
            backup_effects=backup_effects(),
            can_apply=True,
            scope="Recover the exact application and saved settings from this receipt once. The controller will restart. Verify restored inputs and any lost supervisory commands separately.",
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
    ):
        raise ValueError("Confirm a fresh one-use failed start recovery review.")
    options, body = plan["options"], plan["body"]
    rid = options.receipt_id
    async with native.operation(request.operation_id, "apply-failed-start-return"):
        recovery.current_plan(native, plan)
        if selected(native, options)[2] != body["last_event_sha256"]:
            raise ValueError("The receipt changed after review.")
        native.storage.require_capture_capacity()
        async with native.path._path(options) as session:
            PropertyEvidence.pin(session, options.router)
            intent, payload, fresh = await preflight(native, session, options)
            if body.get("capacity_check") != fresh.get("capacity_check") or any(
                body[k] != v for k, v in fresh.items()
            ):
                raise ValueError("The failed start or original changed after the review.")
            recovery.current_plan(native, plan)
            native.path._guard(session)
            native.storage.require_capture_capacity()
            private_write(
                native.storage.capture_folder(intent["backup_id"]) / "failed-start-original.bin",
                payload,
            )
            recovery.current_plan(native, plan)
            if selected(native, options)[2] != body["last_event_sha256"]:
                raise ValueError("The failed-start receipt changed immediately before dispatch.")
            native.storage.event(
                rid,
                fresh["event"],
                {
                    **fresh,
                    "operation_id": request.operation_id,
                    "review_sha256": plan["digest"],
                    "original_return_confirmed": True,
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
                        "failed-start-" + stage,
                        {**detail, "invoke_id": packet.apduInvokeID, "service": packet.apduService},
                    )

                return dispatch

            try:
                await native.dispatch_reviewed_image(
                    session, rid, payload, body["chunk"], before, prefix="failed-start-"
                )
                ready = await native.wait_for_restore_readiness(session, intent)
                if not ready["ready"]:
                    raise ValueError("Startup unconfirmed after returning the original.")
                result = await native.verify(session, intent)
                if (
                    result["status"] != "recovered_original"
                    or result.get("native_sha256") != fresh["native_payload_sha256"]
                    or result.get("operational") is not True
                ):
                    raise ValueError(
                        "Read back the pending recovery. The application and saved data remain unverified."
                    )
            except (ValueError, TimeoutError, OSError) as exc:
                native.storage.event(
                    rid,
                    "failed-start-return-incomplete",
                    {"error": (str(exc) or type(exc).__name__)[:384], "readback_required": True},
                )
                return native.storage.receipt(rid)
            return native.storage.resolve(rid, result)
