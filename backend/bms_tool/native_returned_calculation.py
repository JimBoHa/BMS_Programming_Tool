"""Prove which calculation drawing survived an interrupted valve connection."""

from . import native_elapsed_checkpoint as timer
from . import native_monitor_return as recovery
from . import native_valve_return as returned
from .application_preservation import verify_preservation
from .moi_identity import MoiIdentity, seal, sha
from .native_snapshot_restore import qualify_restore_counters


def _confirmed(native, source, record, prior):
    """Validate one complete original return, including any saved elapsed-time check."""
    it = record["intent"]
    outcome = record["latest_readback"] or {}
    request = it["valve_request"]
    back = outcome.get("recovery", {})
    check = outcome.get("readback", {})
    if (
        record["pending"]
        or it["identity"] != source["identity"]
        or it["target"] != source["target"]
        or it["connector_config"] != source["connector_config"]
        or request["observation_receipt_id"] != source["id"]
        or it["compilation"]["observation"]["receipt_id"] != source["id"]
        or request.get("recovered_valve_receipt_id") != (prior and prior["receipt_id"])
        or it["compilation"]["observation"].get("returned_calculation") != prior
        or outcome.get("status") != "recovered_original"
        or outcome.get("proposed_change_verified") is not False
        or outcome.get("operational") is not True
        or outcome.get("system_status") != 0
        or check.get("identity") != source["identity"]
        or check.get("status") != "verified_new"
        or check.get("errors")
        or back.get("original_backup_id") != it["backup_id"]
        or back.get("original_reviewed_native_sha256") != it["native_payload_sha256"]
    ):
        raise ValueError("Select a confirmed return of this exact calculation and target.")
    image, events = returned.journal(native, record)
    if not events or events[-1]["stage"] != "readback" or events[-1]["detail"] != outcome:
        raise ValueError("The verified return is missing its final readback.")
    original_hash = source["native_payload_sha256"]
    _, previous = recovery.captured(native, it, it["backup_id"])
    _, recovered = recovery.captured(native, it, outcome["verification_capture_id"])
    active = MoiIdentity(image)
    digest = sha(active.data)
    if (
        sha(MoiIdentity(previous[3]).data) != (prior["native_sha256"] if prior else original_hash)
        or MoiIdentity(recovered[3]).data != active.data
        or outcome.get("expected_native_sha256") != digest
        or outcome.get("native_sha256") != digest
    ):
        raise ValueError("The original, restored or observed application no longer matches.")
    preserved = verify_preservation(
        previous, recovered, old_instance=active.instance, new_instance=active.instance
    )
    qualify_restore_counters(recovered, preserved["runtime_counter_changes"])
    if preserved != outcome["preservation"]:
        raise ValueError("Original saved settings did not verify on the returned controller.")
    markers = [i for i, e in enumerate(events) if e["stage"] == timer.EVENT]
    if markers:
        pos = markers[0]
        mark = events[pos]["detail"]
        if (
            len(markers) != 1
            or pos < 2
            or pos + 2 >= len(events)
            or mark.get("verify_returned_valve") is not True
            or mark["receipt_id"] != it["id"]
            or mark["counter"]["original"] != digest
            or mark["intent_sha256"] != it["evidence_sha256"]
            or mark["last_event_sha256"] != seal(events[pos - 1])
            or mark.get("same_elapsed_seconds_confirmed") is not True
            or events[pos + 1]["stage"]
            not in ("elapsed-checkpoint-ack", "elapsed-checkpoint-unconfirmed")
        ):
            raise ValueError("The returned timer confirmation has changed.")
        _, before = recovery.captured(native, it, mark["backup_id"])
        timer.confirm_saved(
            before, recovered, mark["counter"], live=outcome.get("runtime_calibration")
        )
        end = pos + 2
        if events[end]["stage"] == "elapsed-checkpoint-review-required":
            end += 1
        events = events[:pos] + events[end:]
    if any(e["stage"] != "readback" for e in events):
        raise ValueError("A different operation followed the return.")
    return {
        "receipt_id": it["id"],
        "intent_sha256": it["evidence_sha256"],
        "verification_capture_id": outcome["verification_capture_id"],
        "readback_sha256": seal(events[-1]),
        "confirmed_at": events[-1]["created_at"],
        "observation_sha256": original_hash,
        "native_sha256": digest,
        "control_draft_sha256": request["control_draft_sha256"],
    }


def binding(native, source, rid, *, historical=False):
    """Only a continuous sequence of proven returns may follow the calculation."""
    if rid is None:
        return None
    if not historical and native.bacnet.config != source["connector_config"]:
        raise ValueError("Reconnect the exact original calculation route.")
    lineage = []
    for row in native.storage.receipts(include_events=False):
        it = row["intent"]
        if it["target"] != source["target"]:
            continue
        if historical and not lineage and it["id"] != rid:
            continue
        if it == source:
            break
        if (not lineage and it["id"] != rid) or "valve_request" not in it:
            raise ValueError("A different transfer now follows the grouped calculation.")
        lineage.append(it["id"])
    else:
        raise ValueError("The return has no matching calculation receipt.")
    if not lineage:
        raise ValueError("A returned valve receipt is required.")
    prior = None
    for selected in reversed(lineage):
        record = native.storage.receipt(selected)
        if selected != record["intent"]["id"]:
            raise ValueError("The return receipt identity has changed.")
        prior = _confirmed(native, source, record, prior)
    return prior
