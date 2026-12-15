"""Bind a *returned* calculation program to its interrupted valve connection.

A lost transfer is never promoted to a successful connection. The only image
eligible for this path is the effective original from the pre-write backup.
"""

import re

from . import native_empty_valve_start as empty_start
from . import native_failed_start_return as failed
from . import native_interrupted_restore as partial
from . import native_monitor_return as recovery
from .application_files import MAX_FILE_BYTES
from .application_store import read_private
from .moi_identity import MoiIdentity, seal, sha
from .native_recovered_checkpoint import after_restart


def original_dispatch(native, record):
    """Bind the initial interrupted transfer and its reviewed return to the two retained files."""
    from . import native_inline_grouped_valve as valve

    intent = record["intent"]
    rid = intent["id"]
    outcome = record["result"] or {}
    events = record["events"]
    selected = [i for i, e in enumerate(events) if e["stage"] == failed.INTERRUPTED]
    if (
        intent["change_kind"] != valve.KIND
        or intent["operation_profile"] != valve.PROFILE
        or intent.get(valve.CONFIRMATION) is not True
        or intent.get("application_transfer_confirmed") is not True
        or intent["valve_request"].get("previous_valve") is not None
        or outcome.get("status") != "unknown"
        or outcome.get("protocol_accepted") is not False
        or outcome.get("may_have_applied") is not True
        or outcome.get("intent_sha256") != intent["evidence_sha256"]
        or outcome.get("receipt_id") != rid
        or len(selected) != 1
        or any(e["receipt_id"] != rid for e in events)
    ):
        raise ValueError("Select one interrupted valve connection with its original return.")
    index = selected[0]
    folder = native.storage.capture_folder(intent["backup_id"])
    # Compare the exact, sealed dispatch artifact. Never use today's compiler
    # to generate a replacement for the incomplete transfer.
    attempted = read_private(folder / "reviewed-application.bin", MAX_FILE_BYTES)
    if sha(MoiIdentity(attempted).data) != intent["native_payload_sha256"]:
        raise ValueError("The retained valve application differs from its confirmed review.")
    if index == 1:
        empty_start.validate(intent, events[:index])
        empty_start.retained(native, intent, attempted)
        sizes = {0}
    else:
        _, sizes = partial.prefix_layout(native, intent, events[:index], attempted)
    payload, original = recovery.original(native, intent)
    retained = folder / "failed-start-original.bin"
    marker = events[index]["detail"]
    digest = sha(MoiIdentity(payload).data)
    n = marker.get("failed_start", {}).get("compared_bytes")
    if (
        type(n) is not int
        or n not in sizes
        or digest == intent["native_payload_sha256"]
        or read_private(retained, len(payload)) != payload
        or not re.fullmatch(r"[0-9a-f]{64}", marker.get("review_sha256", ""))
        or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", marker.get("operation_id", ""))
    ):
        raise ValueError("The original return or interrupted valve prefix changed.")
    binding = {
        "profile": failed.PROFILE,
        "receipt_id": rid,
        "event": failed.INTERRUPTED,
        "target": intent["target"],
        "identity": intent["identity"],
        "failed_identity": intent["identity"],
        "intent_sha256": intent["evidence_sha256"],
        "last_event_sha256": seal(events[index - 1]),
        "original_capture_id": intent["backup_id"],
        "original_evidence_sha256": original["evidence_sha256"],
        "original_return_confirmed": True,
        "application_transfer_confirmed": True,
        "payload_bytes": len(payload),
        "payload_sha256": sha(payload),
        "native_payload_sha256": digest,
        "failed_start": {
            "status": "interrupted_inline_prefix",
            "compared_bytes": n,
            "prefix_sha256": sha(attempted[:n]),
            "image_sha256": sha(attempted),
            "original_export_sha256": sha(payload),
            "original_snapshot_sha256": original["request"]["restore_snapshot_sha256"],
        },
    }
    if index == 1:
        binding["failed_start"] = empty_start.evidence(intent, events[:index], original, payload)
    if seal({k: marker.get(k) for k in binding}) != seal(binding):
        raise ValueError("The return no longer matches the original valve backup.")
    return payload, marker, events[index + 1 :]


def journal(native, record):
    """Rebuild the reviewed change, the partial transmission and the complete return."""
    from . import native_valve_repair as repair

    payload, marker, events = original_dispatch(native, record)
    target = record["intent"]["target"]
    prefix = "failed-start-"
    if any(e["stage"] == repair.EVENT for e in events):
        marker, events = repair.completed_dispatch(record, payload, marker, events)
        prefix = repair.PREFIX
    rest = after_restart(events, target, payload, marker.get("chunk"), prefix=prefix)
    if rest and rest[0]["stage"] == prefix + "return-incomplete":
        if rest[0]["detail"].get("readback_required") is not True:
            raise ValueError("Invalid return verification marker.")
        rest = rest[1:]
    return payload, rest


def counter_source(native, options, record):
    """Check two independent readbacks after the complete return, before a first save."""
    from .native_elapsed_checkpoint import CHECKPOINT_MODELS, confirmed_source

    intent = record["intent"]
    identity = intent["identity"]
    if (
        not record["pending"]
        or intent["id"] != options.receipt_id
        or native.has_other_pending(options.receipt_id)
        or identity["model-name"] not in CHECKPOINT_MODELS
        or options.expected_firmware not in ("6.2.2.6", "6.2.0.1054")
        or identity["firmware-revision"] != options.expected_firmware
        or identity["device"] != options.device
        or intent["target"] != native.target(options)
        or intent["connector_config"] != native.bacnet.config
        or options.verify_returned_valve is not True
        or options.verify_recovered_restore
        or options.measured_history_sha256 is not None
    ):
        raise ValueError("Select the pending valve return at its exact station and firmware.")
    native.instances._available(intent["target"], returning_monitor=intent["id"])
    native.instances._endpoint(options, native.bacnet.require())
    payload, rest = journal(native, record)
    expected = {
        "native_sha256": sha(MoiIdentity(payload).data),
        "capture_id": intent["backup_id"],
        "saved_counter_verified": False,
        "proposed_change_verified": False,
    }
    reads = [e["detail"] for e in rest[-2:]]
    if (
        len(reads) != 2
        or any(e["stage"] != "readback" for e in rest)
        or reads[-1] != record["latest_readback"]
        or any(
            r.get("returned_image") != expected
            or r.get("readback", {}).get("identity") != identity
            or r["readback"].get("status") != "verified_new"
            or r["readback"].get("errors")
            for r in reads
        )
    ):
        raise ValueError("Verify the same original twice after returning the valve program.")
    return confirmed_source(
        native,
        intent,
        rest[-1],
        reads,
        reads[-1].get("counter_readback") or {},
        payload,
        installed=False,
    )
