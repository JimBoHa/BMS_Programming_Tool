"""Verify an interrupted start with no File 3 dispatch. No write authority."""

from bacpypes3.basetypes import DeviceStatus

from .application_store import read_private
from .moi_identity import sha

STATUS = "empty_after_unanswered_valve_start"


def validate(intent, events):
    observed = intent["compilation"].get("observation", {})
    stamp = observed.get("last_restore_time")
    if (
        intent.get("change_kind") != "inline-grouped-valve"
        or intent.get("valve_connection_confirmed") is not True
        or intent.get("application_transfer_confirmed") is not True
        or intent["compilation"].get("parallel_fan") is not True
        or intent["compilation"].get("controls_outputs") is not True
        or not isinstance(stamp, str)
        or not stamp
        or len(events) != 1
        or events[0]["receipt_id"] != intent["id"]
        or events[0]["stage"] != "dispatch-start-restore"
        or events[0]["detail"].get("service") != 20
        or type(events[0]["detail"].get("invoke_id")) is not int
        or not 0 <= events[0]["detail"]["invoke_id"] <= 255
    ):
        raise ValueError("Require a single unanswered parallel valve start with no File dispatch.")
    return stamp


def retained(native, intent, candidate):
    path = native.storage.capture_folder(intent["backup_id"]) / "reviewed-application.bin"
    if (
        sha(candidate) != intent["payload_sha256"]
        or read_private(path, len(candidate)) != candidate
    ):
        raise ValueError("The retained valve image changed.")


def reservation(intent, result, event, detail):
    """Recheck the single-start exception inside the journal transaction."""
    stamp = validate(intent, [event])
    proof = detail["failed_start"]
    if (
        result.get("status") != "unknown"
        or result.get("protocol_accepted") is not False
        or result.get("may_have_applied") is not True
        or result.get("receipt_id") != intent["id"]
        or result.get("intent_sha256") != intent["evidence_sha256"]
        or detail.get("intent_sha256") != intent["evidence_sha256"]
        or detail.get("receipt_id") != intent["id"]
        or detail.get("original_capture_id") != intent["backup_id"]
        or detail.get("original_return_confirmed") is not True
        or detail.get("application_transfer_confirmed") is not True
        or detail.get("identity") != intent["identity"]
        or detail.get("target") != intent["target"]
        or proof.get("last_restore_time") != stamp
        or proof.get("file_size") != 0
        or proof.get("file_dispatches") != 0
        or proof.get("compared_bytes") != 0
        or proof.get("image_sha256") != intent["payload_sha256"]
        or proof.get("original_export_sha256") != detail.get("payload_sha256")
    ):
        raise ValueError("The empty start no longer matches the pending return.")


async def verify(native, session, intent, events):
    stamp = validate(intent, events)
    device = intent["identity"]["device"]
    read = native.path._read
    native.path._guard(session)
    if (
        await native.instances._identity(session, "device,4194303") != intent["identity"]
        or int(await read(session, device, "system-status")) != DeviceStatus.downloadRequired
        or str(await read(session, device, "last-restore-time")) != stamp
        or int(await read(session, "file,3", "file-size")) != 0
    ):
        raise ValueError(
            "Require the original controller in Download Required with unchanged restore time and an empty File 3."
        )
    native.path._guard(session)


def evidence(intent, events, original, payload):
    return {
        "status": STATUS,
        "last_restore_time": validate(intent, events),
        "compared_bytes": 0,
        "file_size": 0,
        "file_dispatches": 0,
        "image_sha256": intent["payload_sha256"],
        "original_export_sha256": sha(payload),
        "original_snapshot_sha256": original["request"]["restore_snapshot_sha256"],
    }
