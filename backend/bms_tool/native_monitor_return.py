"""One constrained return to the original of a running inline clock trial.

The pending receipt remains locked throughout. Its own verified backup is
the sole possible source. No edited payload or external capture is accepted.
"""

import copy
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from pydantic import Field, StrictBool

from . import native_inline_monitor_transfer as monitor
from .application_preservation import runtime_parameter_changes
from .application_store import private_write, utc
from .device_details import DeviceDetailsRequest
from .models import StrictModel
from .moi_identity import MoiIdentity, seal, sha
from .moi_parameters import ParameterApplication
from .native_counter_readback import SavedCounterMismatch, inspect_elapsed
from .native_snapshot_restore import (
    Hash,
    Identifier,
    qualify_restore_counters,
    require_restore_source,
)
from .property_evidence import PropertyEvidence

PROFILE = "native-clock-original-return/1"
EVENT = "monitor-return-intent"


class ReturnReview(DeviceDetailsRequest):
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    receipt_id: Identifier


class ReturnApply(StrictModel):
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{32}$")
    review_sha256: Hash
    original_return_confirmed: StrictBool
    unresolved_counter_confirmed: StrictBool
    application_transfer_confirmed: StrictBool


def selected(native, options):
    """Only a live, otherwise matching basic proportional clock can enter this path."""
    record = native.storage.receipt(options.receipt_id)
    intent = record["intent"]
    outcome = record["result"] or {}
    read = record["latest_readback"] or {}
    counter = read.get("counter_readback", {})
    execution = read.get("diagnostic_execution", {})
    graph = intent.get("compilation", {})
    if (
        not record["pending"]
        or intent["id"] != options.receipt_id
        or native.has_other_pending(options.receipt_id)
        or intent.get("change_kind") != monitor.KIND
        or intent.get("application_transfer_confirmed") is not True
        or intent["identity"]["firmware-revision"] != "6.2.2.6"
        or intent["identity"]["model-name"] not in monitor.MODELS
        or graph.get("root_layout_version") != 2
        or graph.get("new_records") != 26
        or any(k in graph for k in ("sampling_register", "window_probe", "floating_valve"))
        or intent["identity"]["device"] != options.device
        or intent["target"] != native.target(options)
        or intent["connector_config"] != native.bacnet.config
        or outcome.get("receipt_id") != intent["id"]
        or outcome.get("intent_sha256") != intent["evidence_sha256"]
        or outcome.get("protocol_accepted") is not True
        or any(
            r.get("status") != "unknown"
            or r.get("operational") is not True
            or r.get("native_sha256") != intent["native_payload_sha256"]
            or r.get("expected_native_sha256") != intent["native_payload_sha256"]
            for r in (outcome, read)
        )
        or counter.get("status") != "live_matches_application"
        or counter.get("saved_seconds") != 0
        or execution.get("status") != "advancing"
        or (
            intent.get("scheduled_reissue_object")
            and execution.get("network_inputs", {}).get("status") != "present"
        )
        or not record["events"]
        or any(e["stage"] == EVENT for e in record["events"])
    ):
        raise ValueError(
            "Read back the pending clock receipt at its original station. A single verified "
            "live match and no prior return attempt are required."
        )
    tip = record["events"][-1]
    if tip["receipt_id"] != intent["id"] or tip["stage"] != "readback" or tip["detail"] != read:
        raise ValueError("The last receipt event is no longer this monitor readback.")
    native.instances._available(intent["target"], returning_monitor=intent["id"])
    native.instances._endpoint(options, native.bacnet.require())
    return intent, seal(tip), read


def captured(native, intent, capture_id):
    meta, files = native.storage.load(capture_id)
    if (
        not meta["source_identity_matches"]
        or meta["target"] != intent["target"]
        or meta["device"] != intent["identity"]["device"]
        or meta["identity"] != intent["identity"]
    ):
        raise ValueError("The return capture lost its identity or route.")
    return meta, files


def original(native, intent):
    meta, _ = captured(native, intent, intent["backup_id"])
    image, record = native.restore_source(
        {"restore_capture_id": meta["id"], "restore_snapshot_sha256": meta["evidence_sha256"]}
    )
    require_restore_source(record)
    if (
        record["identity"] != intent["identity"]
        or record["compilation"]["compiled_native_sha256"] != sha(MoiIdentity(image).data)
        or record["compilation"]["compiled_sha256"] != sha(image)
    ):
        raise ValueError("The original recovery image changed.")
    return image, record


def discrepancy(files):
    app = MoiIdentity(files[3])
    _, counters, calculated = runtime_parameter_changes(
        app, ParameterApplication(files[3], files[11], files[12])
    )
    if (
        len(counters) == 1
        and counters[0]["property"] == 33
        and counters[0]["current_saved_value"] == 0
    ):
        try:
            qualify_restore_counters(files, counters)
        except SavedCounterMismatch as exc:
            return exc.change, calculated
    raise ValueError("The clock requires one isolated lower elapsed counter. Read back again.")


async def preflight(native, options, session):
    intent, tip, read = selected(native, options)
    identity = intent["identity"]
    if (await native.identity(session, options.device))[0] != identity:
        raise ValueError("The operating identity differs from the clock trial.")
    archive, expected = captured(native, intent, read["verification_capture_id"])
    payload, record = original(native, intent)
    trial = monitor.reconstruct(native, intent)
    if MoiIdentity(expected[3]).data != MoiIdentity(trial).data:
        raise ValueError("The current image differs from the verified observation trial.")
    counter, calculated = discrepancy(expected)
    capture, files, chunk = await native.capture_session(options, session, identity=identity)
    if not capture["source_identity_matches"] or files != expected:
        raise ValueError("The application or saved data changed since readback. Read back again.")
    # Match the live elapsed value to both the trial and the approved original.
    evidence = await inspect_elapsed(native, session, intent, files, counter)
    if (
        not evidence
        or evidence != read["counter_readback"]
        or evidence["status"] != "live_matches_application"
    ):
        raise ValueError("The live counter or its point identity changed.")
    restored = await inspect_elapsed(
        native,
        session,
        {**intent, "native_payload_sha256": sha(MoiIdentity(payload).data)},
        {3: payload},
        counter,
    )
    if restored != evidence:
        raise ValueError("The retained original would change the current live elapsed value.")
    await native.check_application_capacity(session, payload)
    graph = intent["compilation"]
    values = await monitor.operating_state(native, session, identity, graph, clock_monitor=True)
    clock = await monitor.observe_execution(native, session, intent)
    if clock["status"] != "advancing" or (
        intent.get("scheduled_reissue_object")
        and clock.get("network_inputs", {}).get("status") != "present"
    ):
        raise ValueError("The diagnostic clock or coordinated command owners changed.")
    await monitor.guard_network_commands(
        native,
        session,
        identity,
        files,
        graph["root"],
        SimpleNamespace(**intent),
    )
    if (await native.identity(session, options.device))[0] != identity:
        raise ValueError("The responding controller changed during review.")
    binding = {
        "profile": PROFILE,
        "target": intent["target"],
        "identity": identity,
        "change_kind": "monitor-original-return",
        "receipt_id": intent["id"],
        "intent_sha256": intent["evidence_sha256"],
        "last_event_sha256": tip,
        "observation_capture_id": archive["id"],
        "observation_snapshot_sha256": archive["evidence_sha256"],
        "original_capture_id": intent["backup_id"],
        "original_evidence_sha256": record["evidence_sha256"],
        "payload_sha256": sha(payload),
        "native_payload_sha256": sha(MoiIdentity(payload).data),
        "live_counter": evidence,
        "calculated_changes": calculated,
        "network_input_checks": {
            k: intent[k] for k in ("scheduled_reissue_object", "auto_reissue_object") if k in intent
        },
    }
    return binding, capture, values, payload, chunk


async def review_return(native, options):
    from .native_applications import PLAN_SECONDS, backup_effects

    async with native.operation(options.operation_id, "review-clock-original-return"):
        selected(native, options)
        app, config = native.bacnet.require(), copy.deepcopy(native.bacnet.config)
        async with native.path._path(options) as session:
            PropertyEvidence.pin(session, options.router)
            binding, capture, values, _, _ = await preflight(native, options, session)
            native.path._guard(session)
        if selected(native, options)[1] != binding["last_event_sha256"]:
            raise ValueError("The receipt changed during review.")
        body = {
            **binding,
            "capture_id": capture["id"],
            "snapshot_sha256": capture["evidence_sha256"],
            "live_values": values,
            "created_at": utc(),
            "expires_at": (datetime.now(UTC) + timedelta(seconds=PLAN_SECONDS)).isoformat(),
            "backup_effects": backup_effects(),
            "scope": "Return the pre-trial application once. This restarts control and may clear "
            "incoming commands. The saved elapsed-time discrepancy remains open until verified.",
            "can_apply": True,
        }
        return native.retain_plan(body, options, app, config)


def current_plan(native, plan):
    if (
        time.monotonic() >= plan["expires"]
        or native.bacnet.require() is not plan["app"]
        or native.bacnet.config != plan["config"]
        or seal(native.credentials.get()) != plan["credentials_digest"]
        or seal(plan["body"]) != plan["digest"]
    ):
        raise ValueError("The connection, credentials or return review changed or expired.")


async def apply_return(native, request):
    plan = native.plans.pop(request.token, None)
    if (
        not plan
        or plan["body"].get("profile") != PROFILE
        or request.review_sha256 != plan["digest"]
        or not isinstance(plan["options"], ReturnReview)
        or not request.application_transfer_confirmed
        or not request.unresolved_counter_confirmed
        or not request.original_return_confirmed
    ):
        raise ValueError("Confirm the unused exact-original return and unresolved elapsed time.")
    options, body = plan["options"], plan["body"]
    rid = options.receipt_id
    async with native.operation(request.operation_id, "apply-clock-original-return"):
        current_plan(native, plan)
        intent, tip, _ = selected(native, options)
        if tip != body["last_event_sha256"]:
            raise ValueError("The clock readback changed after review.")
        review, reviewed = captured(native, intent, body["capture_id"])
        if review["evidence_sha256"] != body["snapshot_sha256"]:
            raise ValueError("The reviewed application snapshot changed.")
        native.storage.require_capture_capacity(2)
        async with native.path._path(options) as session:
            PropertyEvidence.pin(session, options.router)
            binding, fresh, _, payload, chunk = await preflight(native, options, session)
            if (
                any(body[k] != v for k, v in binding.items())
                or reviewed != captured(native, intent, fresh["id"])[1]
            ):
                raise ValueError(
                    "The current application, counter or original changed after review."
                )
            native.storage.require_capture_capacity()
            private_write(
                native.storage.capture_folder(fresh["id"]) / "reviewed-application.bin", payload
            )
            if selected(native, options)[1] != tip or original(native, intent)[0] != payload:
                raise ValueError("The selected original changed before dispatch.")
            current_plan(native, plan)
            native.path._guard(session)
            native.storage.event(
                rid,
                EVENT,
                {
                    **binding,
                    "operation_id": request.operation_id,
                    "review_sha256": plan["digest"],
                    "review_capture_id": review["id"],
                    "backup_id": fresh["id"],
                    "original_return_confirmed": True,
                    "unresolved_counter_confirmed": True,
                    "application_transfer_confirmed": True,
                },
            )

            def before(stage, detail):
                def dispatch(packet):
                    PropertyEvidence(native.path).guard(session)
                    native.storage.event(
                        rid,
                        "return-" + stage,
                        {
                            **detail,
                            "invoke_id": packet.apduInvokeID,
                            "service": packet.apduService,
                        },
                    )

                return dispatch

            try:
                await native.dispatch_reviewed_image(
                    session, rid, payload, chunk, before, prefix="return-"
                )
                ready = await native.wait_for_restore_readiness(session, intent)
                if not ready["ready"]:
                    raise ValueError("Startup unconfirmed after the original return.")
                result = await native.verify(session, intent)
            except (ValueError, TimeoutError, OSError) as exc:
                native.storage.event(
                    rid,
                    "return-incomplete",
                    {
                        "error": (str(exc) or type(exc).__name__)[:512],
                        "readback_required": True,
                    },
                )
                return native.storage.receipt(rid)
            return native.storage.resolve(rid, result)
