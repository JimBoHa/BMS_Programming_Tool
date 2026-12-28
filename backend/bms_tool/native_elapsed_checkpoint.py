"""One exact nonzero elapsed-time checkpoint on a verified installed or returned image.

A running counter and its saved parameter are independent observations.
Never infer a stored value from an acknowledgement or a live reading.
"""

import copy
from datetime import UTC, datetime, timedelta
from typing import Literal

from bacpypes3.apdu import SimpleAckPDU, WritePropertyRequest
from bacpypes3.basetypes import DateTime, PriorityArray, StatusFlags
from bacpypes3.constructeddata import Any
from bacpypes3.primitivedata import Boolean, CharacterString, Enumerated, ObjectIdentifier, Unsigned
from pydantic import Field, StrictBool, model_validator

from . import native_monitor_return as recovery
from . import native_reheat_60_pilot as fx60
from . import native_runtime_calibration as calibration
from .application_preservation import runtime_parameter_changes
from .application_store import utc
from .device_details import DeviceDetailsRequest
from .instance_method import IDENTITY_FIELDS
from .models import StrictModel
from .moi_identity import MoiIdentity, seal, sha
from .moi_parameters import ParameterApplication
from .native_counter_readback import counter_reads
from .native_inactive_priority import priority_state
from .native_snapshot_restore import Hash, Identifier, records
from .property_evidence import PropertyEvidence

PROFILE = "native-elapsed-checkpoint/1"
EVENT = "elapsed-checkpoint-intent"
CHECKPOINT_MODELS = frozenset({"FX-PCV1630-0", "MS-VMA1630-0"})


class CheckpointReview(DeviceDetailsRequest):
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    receipt_id: Identifier
    verify_inactive_priority_16: StrictBool = False


class CheckpointApply(StrictModel):
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{32}$")
    review_sha256: Hash
    same_elapsed_seconds_confirmed: StrictBool


class InstalledReview(CheckpointReview):
    """Separate, explicit workflow for the image the application writer just installed."""

    expected_firmware: Literal["6.2.2.6", "6.2.0.1054", "6.0.0.0165"] = "6.2.2.6"
    recover_missing_file_reply: StrictBool = False
    max_extra_file_reads: int = Field(
        default=1, strict=True, ge=1, le=3, exclude_if=lambda v: v == 1
    )
    slow_identity_reads: StrictBool = False
    recover_missing_counter_reply: StrictBool = False
    verify_recovered_restore: StrictBool = False
    verify_returned_valve: StrictBool = Field(default=False, exclude_if=lambda v: not v)
    measured_history_sha256: Hash | None = Field(default=None, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def require_file_recovery(self):
        if self.max_extra_file_reads > 1 and not self.recover_missing_file_reply:
            raise ValueError("Enable missing file reply recovery before increasing its limit.")
        return self


def identity_scope(native, options, session):
    if not isinstance(options, InstalledReview) or not options.slow_identity_reads:
        return {}
    session["slow_identity_properties"] = frozenset(
        (options.device, key) for key in ("object-identifier", *IDENTITY_FIELDS)
    )
    return {"identity_read_seconds": max(native.path.timeout, 4.0)}


def read_budget(options):
    budget = {}
    if isinstance(options, InstalledReview) and options.recover_missing_file_reply:
        budget["file_read_recovery"] = {
            "maximum_extra_reads": options.max_extra_file_reads,
            "attempts": [],
        }
    if isinstance(options, InstalledReview) and options.recover_missing_counter_reply:
        budget["counter_read_recovery"] = {"maximum_extra_reads": 2, "attempts": []}
    return budget


def installed_source(native, options, record):
    from . import native_snapshot_restore as restore
    from .native_applications import INLINE_OPERATIONS

    intent = record["intent"]
    outcome = record["result"] or {}
    identity = intent["identity"]
    events = record["events"]
    digest = intent["native_payload_sha256"]
    if (
        not record["pending"]
        or native.has_other_pending(options.receipt_id)
        or intent["id"] != options.receipt_id
        or intent["target"] != native.target(options)
        or identity["device"] != options.device
        or identity["model-name"] not in CHECKPOINT_MODELS
        or options.expected_firmware not in ("6.2.2.6", "6.2.0.1054", fx60.FIRMWARE)
        or identity["firmware-revision"] != options.expected_firmware
        or native.bacnet.config != intent["connector_config"]
        or intent.get("application_transfer_confirmed") is not True
        or outcome.get("receipt_id") != intent["id"]
        or outcome.get("intent_sha256") != intent["evidence_sha256"]
        or outcome.get("status") != "unknown"
        or outcome.get("protocol_accepted") is not True
        or not events
        or events[-1]["stage"] != "readback"
        or events[-1]["detail"] != record["latest_readback"]
        or any(
            e["stage"]
            in {
                EVENT,
                recovery.EVENT,
                "failed-start-return-intent",
                "interrupted-trial-return-intent",
                "interrupted-recovery-intent",
            }
            for e in events
        )
        or any(
            sum(e["stage"] == label for e in events) != 1
            for label in ("application-file-acknowledged", "ack-end-restore")
        )
    ):
        raise ValueError(
            "Select the acknowledged, pending installation without a previous checkpoint or return."
        )
    native.instances._available(intent["target"], returning_monitor=intent["id"])
    native.instances._endpoint(options, native.bacnet.require())
    kind = intent["change_kind"]
    operation = INLINE_OPERATIONS.get(kind)
    if options.expected_firmware == fx60.FIRMWARE:
        fx60.require_installed_timer(native.storage, intent, outcome.get("counter_readback") or {})
    if (
        kind == "application-restore"
        and intent["operation_profile"] == restore.PROFILE
        and intent.get("historical_application_confirmed") is True
    ):
        payload = restore.reconstruct_intent(native.storage, intent)
    elif (
        kind in {"inline-monitor", "inline-grouped-observation", "inline-grouped-valve"}
        and operation is not None
        and intent["operation_profile"] == operation.PROFILE
        and intent.get(operation.CONFIRMATION) is True
    ):
        payload = operation.reconstruct(native, intent)
    else:
        raise ValueError("Select a supported inline trial or retained-image installation.")
    if sha(payload) != intent["payload_sha256"] or sha(MoiIdentity(payload).data) != digest:
        raise ValueError("The exact installed application cannot be independently reconstructed.")
    reads = [outcome] + [e["detail"] for e in events if e["stage"] == "readback"]
    references = reads[-2:]
    live = references[-1].get("counter_readback") or {}
    if any(r.get("returned_image") for r in references):
        raise ValueError("The stored evidence refers to a returned original.")
    return confirmed_source(
        native,
        intent,
        events[-1],
        references,
        live,
        payload,
        installed=True,
        measured_history=options.measured_history_sha256,
    )


def source(native, options):
    record = native.storage.receipt(options.receipt_id)
    if isinstance(options, InstalledReview):
        if options.expected_firmware == fx60.FIRMWARE and (
            options.verify_returned_valve
            or options.verify_recovered_restore
            or options.measured_history_sha256
        ):
            raise ValueError("Release 60 requires the installed program with unchanged counters.")
        if options.verify_returned_valve:
            from .native_valve_return import counter_source

            return counter_source(native, options, record)
        if options.verify_recovered_restore:
            if options.measured_history_sha256:
                raise ValueError("Measured history requires an acknowledged grouped installation.")
            from .native_recovered_checkpoint import recovered_source

            return recovered_source(native, options, record)
        return installed_source(native, options, record)
    intent = record["intent"]
    identity = intent["identity"]
    events = record["events"]
    restored = [e for e in events if e["stage"] == recovery.EVENT]
    if (
        not record["pending"]
        or native.has_other_pending(options.receipt_id)
        or intent["id"] != options.receipt_id
        or intent["change_kind"] != "inline-monitor"
        or intent["target"] != native.target(options)
        or identity["device"] != options.device
        or identity["model-name"] not in CHECKPOINT_MODELS
        or identity["firmware-revision"] != "6.2.2.6"
        or native.bacnet.config != intent["connector_config"]
        or len(restored) != 1
        or any(e["stage"] == EVENT for e in events)
    ):
        raise ValueError(
            "Select the pending original return at its exact station with no earlier checkpoint attempt."
        )
    native.instances._available(intent["target"], returning_monitor=intent["id"])
    native.instances._endpoint(options, native.bacnet.require())
    mark = restored[0]
    after = events[events.index(mark) + 1 :]
    recalls = [e["detail"] for e in after if e["stage"] == "readback"]
    recovery_request = mark["detail"]
    payload, original = recovery.original(native, intent)
    digest = sha(MoiIdentity(payload).data)
    live = recovery_request["live_counter"]
    if (
        recovery_request["profile"] != recovery.PROFILE
        or recovery_request["receipt_id"] != intent["id"]
        or recovery_request["identity"] != identity
        or recovery_request["target"] != intent["target"]
        or recovery_request["intent_sha256"] != intent["evidence_sha256"]
        or recovery_request["original_return_confirmed"] is not True
        or recovery_request["original_capture_id"] != intent["backup_id"]
        or recovery_request["original_evidence_sha256"] != original["evidence_sha256"]
        or recovery_request["native_payload_sha256"] != digest
        or recovery_request["payload_sha256"] != sha(payload)
        or sum(e["stage"] == "return-ack-end-restore" for e in after) != 1
        or len(recalls) < 2
        or after[-1]["stage"] != "readback"
        or recalls[-1] != record["latest_readback"]
    ):
        raise ValueError(
            "Verify the same isolated elapsed discrepancy twice on the returned original."
        )
    return confirmed_source(native, intent, after[-1], recalls[-2:], live, payload, installed=False)


def confirmed_source(
    native, intent, tip, recalls, live, payload, *, installed, measured_history=None
):
    desired = live.get("live_seconds")
    digest = sha(MoiIdentity(payload).data)
    if (
        len(recalls) != 2
        or type(desired) is not int
        or not 0 < desired <= 4294967295
        or live.get("application_seconds") != desired
        or live.get("status") != "live_matches_application"
        or live.get("saved_seconds") != 0
        or live.get("property") != 33
        or int(ObjectIdentifier(live["object"])[0]) != 5
        or any(
            r.get("status") != "unknown"
            or r.get("operational") is not True
            or r.get("system_status") != 0
            or r.get("counter_readback") != live
            or r.get("native_sha256") != digest
            or not r.get("verification_capture_id")
            or (
                not installed
                and r.get("returned_image", {}).get("saved_counter_verified") is not False
            )
            for r in recalls[-2:]
        )
        or recalls[-2]["verification_capture_id"] == recalls[-1]["verification_capture_id"]
    ):
        raise ValueError(
            "Verify the same isolated elapsed discrepancy twice on the selected program."
        )
    _, initial = recovery.captured(native, intent, intent["backup_id"])
    saved = ParameterApplication(initial[3], initial[11], initial[12])
    app = MoiIdentity(payload)
    for observation in recalls[-2:]:
        _, files = recovery.captured(native, intent, observation["verification_capture_id"])
        change, _ = recovery.discrepancy(files)
        if sha(MoiIdentity(files[3]).data) != digest or change["application_value"] != desired:
            raise ValueError("The stored returned image differs from the verified original.")
        ref = (change["class"] << 22) | change["instance"]
        item = records(app)[ref]
        name = app.reader.scalar(item, 2390)
        if (
            not name
            or app.reader.scalar(item, 75) != live["object"]
            or app.reader.scalar(item, 33) != desired
            or not any(
                (v["class"], v["instance"], v["property"])
                == (change["class"], change["instance"], 33)
                for v in saved.parameters
            )
        ):
            raise ValueError(
                "No single matching elapsed property in the original saved configuration."
            )
    position = elapsed_location(files, change, live["object"])
    original_position = elapsed_location(initial, change, live["object"])
    if measured_history is not None:
        from .native_measured_elapsed import verify

        if not installed or name != "ZN-TOCC":
            raise ValueError(
                "Expected the measured temporary occupancy point of an installed image."
            )
        verify(
            native,
            intent,
            initial,
            recalls,
            evidence=measured_history,
            obj=live["object"],
            seconds=desired,
        )
    elif initial[12][original_position : original_position + 4] != desired.to_bytes(4, "big"):
        raise ValueError("The verified original did not store the same positive elapsed time.")
    if files[12][position : position + 4] != bytes(4):
        raise ValueError("An elapsed checkpoint requires the original zero storage discrepancy.")
    return (
        intent,
        seal(tip),
        files,
        {"object": live["object"], "name": name, "seconds": desired, "original": digest},
    )


async def point(native, session, intent, bound, *, verify_inactive_priority_16=False, missed=None):
    device = intent["identity"]["device"]
    with counter_reads(native, session, device, missed) as atomic:
        return await read_point(native, session, intent, bound, atomic, verify_inactive_priority_16)


async def read_point(native, session, intent, bound, atomic, verify_inactive_priority_16):
    obj = bound["object"]
    device = intent["identity"]["device"]

    async def read(pid, kind):
        return await atomic(session, obj, pid, kind)

    if (
        (await native.identity(session, device))[0] != intent["identity"]
        or int(await atomic(session, device, 112, Enumerated)) != 0
        or str(await read(75, ObjectIdentifier)) != obj
        or str(await read(77, CharacterString)) != bound["name"]
        or int(await read(103, Enumerated)) != 0
        or bool(await read(81, Boolean))
        or any(await read(111, StatusFlags))
        or int(await read(36, Enumerated)) != 0
    ):
        raise ValueError("The station or counter identity or health changed.")
    priorities = list(await read(87, PriorityArray))
    ownership = priority_state(priorities, verify_inactive_priority_16=verify_inactive_priority_16)
    timestamps = {}
    for pid in (16, 114, 115):
        stamp = await read(pid, DateTime)
        timestamps[str(pid)] = [list(stamp.date), list(stamp.time)]
    count = int(await read(15, Unsigned))
    if int(await read(85, Enumerated)) != 0 or int(await read(33, Unsigned)) != bound["seconds"]:
        raise ValueError(
            "The binary point is no longer inactive at the exact current elapsed time."
        )
    return {"timestamps": timestamps, "change_count": count, **ownership}


async def prepare(native, options, session, recovery_info):
    intent, tip, current, bound = source(native, options)
    wait = identity_scope(native, options, session)
    native.phase("checking the inactive counter before backup")
    check = {
        "verify_inactive_priority_16": options.verify_inactive_priority_16,
        "missed": recovery_info.get("counter_read_recovery", {}).get("attempts"),
    }
    before = await point(native, session, intent, bound, **check)
    extra = {}
    if "file_read_recovery" in recovery_info:
        recovery = recovery_info["file_read_recovery"]
        extra["file_recovery"] = recovery["attempts"]
        if recovery["maximum_extra_reads"] > 1:
            extra["file_recovery_limit"] = recovery["maximum_extra_reads"]
    capture, files, _ = await native.capture_session(
        options, session, identity=intent["identity"], **extra
    )
    native.phase("checking saved data and the inactive counter after backup")
    if not capture["source_identity_matches"] or files != current:
        raise ValueError("The returned program or saved data changed. Read back again.")
    if await point(native, session, intent, bound, **check) != before:
        raise ValueError("Binary state history changed during preflight.")
    if isinstance(options, InstalledReview) and options.measured_history_sha256:
        from .native_measured_elapsed import recheck

        await recheck(native, session, intent, bound, before, options.measured_history_sha256)
        wait["measured_history_sha256"] = options.measured_history_sha256
    if source(native, options)[1] != tip:
        raise ValueError("The stored counter readback changed during review.")
    return (
        intent,
        capture,
        files,
        {
            "profile": PROFILE,
            "receipt_id": intent["id"],
            "tip": tip,
            "identity": intent["identity"],
            "target": intent["target"],
            "intent_sha256": intent["evidence_sha256"],
            "counter": bound,
            "history": before,
            "property": 33,
            "saved_seconds": 0,
            **wait,
            **(
                {"verify_recovered_restore": True}
                if isinstance(options, InstalledReview) and options.verify_recovered_restore
                else {}
            ),
            **(
                {
                    "image": "returned-original",
                    "verify_returned_valve": True,
                    "expected_firmware": options.expected_firmware,
                }
                if isinstance(options, InstalledReview) and options.verify_returned_valve
                else {"image": "installed", "expected_firmware": options.expected_firmware}
                if isinstance(options, InstalledReview)
                else {}
            ),
        },
    )


async def review(native, options):
    from .native_applications import PLAN_SECONDS, backup_effects

    async with native.operation(options.operation_id, "review-elapsed-checkpoint"):
        source(native, options)
        native.storage.require_capture_capacity()
        app, config = native.bacnet.require(), copy.deepcopy(native.bacnet.config)
        async with native.path._path(options) as session:
            PropertyEvidence.pin(session, options.router)
            reads = read_budget(options)
            _, capture, _, binding = await prepare(native, options, session, reads)
            native.path._guard(session)
        body = {
            **binding,
            **reads,
            "capture_id": capture["id"],
            "snapshot_sha256": capture["evidence_sha256"],
            "can_apply": True,
            "created_at": utc(),
            "expires_at": (datetime.now(UTC) + timedelta(seconds=PLAN_SECONDS)).isoformat(),
            "scope": "Write the existing nonzero elapsed seconds once to the inactive binary value. Verify the saved copy separately. No command, counter reset or program transfer.",
            "backup_effects": backup_effects(),
        }
        return native.retain_plan(body, options, app, config)


async def apply(native, request, *, installed=False):
    plan = native.plans.pop(request.token, None)
    if (
        not plan
        or plan["body"].get("profile") != PROFILE
        or request.review_sha256 != plan["digest"]
        or type(plan["options"]) is not (InstalledReview if installed else CheckpointReview)
        or not request.same_elapsed_seconds_confirmed
    ):
        raise ValueError("Confirm the exact unused same-value elapsed review.")
    options, body = plan["options"], plan["body"]
    rid = options.receipt_id
    async with native.operation(request.operation_id, "apply-elapsed-checkpoint"):
        recovery.current_plan(native, plan)
        if installed and (
            options.expected_firmware != body.get("expected_firmware")
            or options.expected_firmware != body["identity"]["firmware-revision"]
        ):
            raise ValueError("The reviewed installation firmware changed.")
        if installed and options.verify_recovered_restore is not body.get(
            "verify_recovered_restore", False
        ):
            raise ValueError("The recovered restore selection changed.")
        if installed and options.verify_returned_valve is not body.get(
            "verify_returned_valve", False
        ):
            raise ValueError("The returned valve selection changed.")
        intent, tip, _, _ = source(native, options)
        if tip != body["tip"]:
            raise ValueError("A newer observation invalidated this review.")
        meta, old = recovery.captured(native, intent, body["capture_id"])
        if meta["evidence_sha256"] != body["snapshot_sha256"]:
            raise ValueError("The reviewed capture changed.")
        native.storage.require_capture_capacity(2)
        async with native.path._path(options) as session:
            PropertyEvidence.pin(session, options.router)
            reads = read_budget(options)
            if ("counter_read_recovery" in reads) != ("counter_read_recovery" in body):
                raise ValueError("The reviewed counter read recovery option changed.")
            if ("file_read_recovery" in reads) != ("file_read_recovery" in body) or (
                "file_read_recovery" in reads
                and reads["file_read_recovery"]["maximum_extra_reads"]
                != body["file_read_recovery"].get("maximum_extra_reads")
            ):
                raise ValueError("The reviewed file recovery option changed.")
            if isinstance(options, InstalledReview) and options.slow_identity_reads != (
                "identity_read_seconds" in body
            ):
                raise ValueError("The reviewed device identity timing changed.")
            if options.verify_inactive_priority_16 != ("inactive_priority_16" in body["history"]):
                raise ValueError("The reviewed priority confirmation changed.")
            if getattr(options, "measured_history_sha256", None) != body.get(
                "measured_history_sha256"
            ):
                raise ValueError("The selected measured history changed.")
            _, fresh, files, proof = await prepare(native, options, session, reads)
            if files != old or any(body[k] != v for k, v in proof.items()):
                raise ValueError("The counter, binary history or returned configuration changed.")
            recovery.current_plan(native, plan)
            counter = proof["counter"]
            packet = WritePropertyRequest(
                objectIdentifier=ObjectIdentifier(counter["object"]),
                propertyIdentifier=33,
                propertyValue=Any(Unsigned(counter["seconds"])),
            )
            if source(native, options)[1] != tip:
                raise ValueError("The pending receipt changed before the checkpoint.")

            def before(pdu):
                PropertyEvidence(native.path).guard(session)
                recovery.current_plan(native, plan)
                if source(native, options)[1] != tip:
                    raise ValueError("The pending receipt changed at dispatch.")
                native.storage.event(
                    rid,
                    EVENT,
                    {
                        **proof,
                        **reads,
                        "last_event_sha256": tip,
                        "operation_id": request.operation_id,
                        "review_sha256": plan["digest"],
                        "review_capture_id": meta["id"],
                        "backup_id": fresh["id"],
                        "invoke_id": pdu.apduInvokeID,
                        "service": pdu.apduService,
                        "same_elapsed_seconds_confirmed": True,
                    },
                )

            try:
                await native.files.exchange(session, packet, SimpleAckPDU, before_send=before)
            except (ValueError, TimeoutError, OSError) as exc:
                if not any(e["stage"] == EVENT for e in native.storage.receipt(rid)["events"]):
                    raise
                native.storage.event(
                    rid,
                    "elapsed-checkpoint-unconfirmed",
                    {"error": str(exc)[:256], "repeated": False},
                )
            else:
                native.storage.event(
                    rid, "elapsed-checkpoint-ack", {"invoke_id": packet.apduInvokeID}
                )
            # Even a lost reply can be followed by an independent read. Never retry the write.
            try:
                native.phase("checking the inactive counter after dispatch")
                check = {"verify_inactive_priority_16": options.verify_inactive_priority_16}
                state = await point(native, session, intent, counter, **check)
                if state != proof["history"]:
                    raise ValueError("The state count or a reset timestamp changed.")
                kwargs = (
                    {"recover_missing_file_reply": True} if "file_read_recovery" in reads else {}
                )
                if kwargs and reads["file_read_recovery"]["maximum_extra_reads"] > 1:
                    kwargs["max_extra_file_reads"] = reads["file_read_recovery"][
                        "maximum_extra_reads"
                    ]
                observed = await native.verify(session, intent, **kwargs)
                native.phase("checking counter history after independent verification")
                if await point(native, session, intent, counter, **check) != state:
                    raise ValueError("The binary state history changed during verification.")
                checking_new = installed and not options.verify_returned_valve
                if observed.get("status") == ("verified" if checking_new else "recovered_original"):
                    _, post = recovery.captured(native, intent, observed["verification_capture_id"])
                    confirm_saved(old, post, counter, live=observed.get("runtime_calibration"))
                elif observed.get("status") != "unknown":
                    raise ValueError("Unexpected return status. Check the receipt.")
            except (ValueError, TimeoutError, OSError) as exc:
                native.storage.event(
                    rid,
                    "elapsed-checkpoint-review-required",
                    {"error": str(exc)[:256], "repeated": False},
                )
                return native.storage.receipt(rid)
            return native.storage.resolve(rid, observed)


def _appended_offset(old, post, live):
    """Recognize one new calculated offset only when the complete live read agrees."""
    row = post[11][len(old[11]) :]
    if (
        not post[11].startswith(old[11])
        or len(row) != 16
        or row[:2] != b"\x00\x10"
        or int.from_bytes(row[6:8], "big") != 3506
        or row[8:10] != b"\x6f\x04"
        or int.from_bytes(row[10:12], "big") != 570
        or int.from_bytes(row[12:14], "big") != len(old[12])
        or len(post[12]) != len(old[12]) + 5
    ):
        raise ValueError("The application or saved parameter layout changed.")
    # Parse all three original files as captured. Check duplicate selectors,
    # exact storage coverage, types and checksums before interpreting any value.
    observed = MoiIdentity(post[3])
    saved = ParameterApplication(post[3], post[11], post[12])
    summary, counters, calculated = runtime_parameter_changes(observed, saved)
    oid = int.from_bytes(row[2:6], "big")
    instance = oid & 4194303
    obj = str(ObjectIdentifier((oid >> 22, instance)))
    candidates = calibration.candidates(post[3])
    selected = [field for field in candidates if field["object"] == obj]
    if (
        not isinstance(live, dict)
        or live.get("profile") != calibration.PROFILE
        or live.get("complete") is not True
        or live.get("read_only") is not True
        or live.get("field_writes") is not False
        or not isinstance(live.get("fields"), list)
        or len(live["fields"]) != live.get("total")
        or len(live["fields"]) != len(candidates)
        or len(selected) != 1
        or counters
        or len(summary["changed_parameters"]) != 1
        or len(calculated) != 1
    ):
        raise ValueError("Incomplete evidence for a new calculated flow offset.")
    value = calculated[0]
    for expected, measured in zip(candidates, live["fields"], strict=True):
        if (
            not isinstance(measured, dict)
            or measured.get("status") != "ok"
            or any(measured.get(k) != v for k, v in expected.items())
        ):
            raise ValueError("Live flow offset identity differs from the application.")
        if expected["object"] == obj and (
            (value["class"], value["instance"], value["property"]) != (570, instance, 3506)
            or value["application_value"] != expected["application_value"]
            or type(measured.get("live_value")) is not float
            or measured["live_value"] != value["current_saved_value"]
        ):
            raise ValueError("Live and saved flow offsets differ.")


def confirm_saved(old, post, counter, *, live=None):
    """Every original byte outside the elapsed field and its checksum must match."""
    if old[3] != post[3]:
        raise ValueError("The application or saved parameter layout changed.")
    if old[11] != post[11] or len(old[12]) != len(post[12]):
        _appended_offset(old, post, live)
    change, _ = recovery.discrepancy(old)
    before = MoiIdentity(old[3])
    ref = (change["class"] << 22) | change["instance"]
    item = records(before)[ref]
    if (
        before.reader.scalar(item, 75) != counter["object"]
        or before.reader.scalar(item, 33) != counter["seconds"]
    ):
        raise ValueError("Unexpected elapsed selector in the current return.")
    # ParameterApplication verifies each selector, storage width, bounds and checksum.
    saved = ParameterApplication(post[3], post[11], post[12])
    selected = [
        v
        for v in saved.parameters
        if (v["class"], v["instance"], v["property"]) == (change["class"], change["instance"], 33)
    ]
    if len(selected) != 1 or selected[0]["changed"]:
        raise ValueError("The stored seconds differ from the current elapsed value.")
    pos = elapsed_location(old, change, counter["object"])
    if (
        old[12][:pos] != post[12][:pos]
        or old[12][pos + 5 :] != post[12][pos + 5 : len(old[12])]
        or post[12][pos : pos + 4] != counter["seconds"].to_bytes(4, "big")
    ):
        raise ValueError("The saved configuration did not change only at the elapsed selector.")


def elapsed_location(files, change, obj):
    from .moi_parameters import STORAGE

    oid = ObjectIdentifier(obj)
    expected = (int(oid[0]) << 22) | int(oid[1])
    offset = 0
    data = files[11]
    while offset < len(data):
        size = int.from_bytes(data[offset : offset + 2], "big")
        if size < 14 or offset + size > len(data):
            raise ValueError("Invalid saved directory.")
        row = data[offset : offset + size]
        offset += size
        if int.from_bytes(row[2:6], "big") == expected and int.from_bytes(row[6:8], "big") == 33:
            if (
                size != 16
                or row[8] not in (0x6F, 0xEF)
                or STORAGE.get(row[9]) != (4, Unsigned)
                or int.from_bytes(row[10:12], "big") != change["class"]
            ):
                raise ValueError("Unsupported elapsed storage.")
            return int.from_bytes(row[12:14], "big")
    raise ValueError("Missing saved elapsed selector.")
