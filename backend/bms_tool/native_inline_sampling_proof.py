"""Bind both successful sampling trials and their recoveries to the current application."""

import math
from datetime import datetime

from . import native_inline_monitor_transfer as monitor
from . import native_snapshot_restore as restore
from . import native_window_log as journal
from . import native_window_observation as observation
from .moi_identity import MoiIdentity, sha


def application_shape(app):
    """For history only, compare every byte except the calculated pressure offset.

    The live transfer still checks the full fresh application and parameters.
    Never copy offsets out of an earlier observation or change a calibration.
    """
    data = bytearray(app.data)
    for record in app.records:
        if record["class_id"] != 570:
            continue
        item = record["properties"].get(3506)
        if not item:
            continue
        scalar = item.get("scalar") or {}
        if (
            scalar.get("datatype") != "Real"
            or not isinstance(scalar.get("value"), float)
            or not math.isfinite(scalar["value"])
        ):
            raise ValueError("Unrecognized flow calibration encoding in the original application.")
        a, b = item["value_start_offset"], item["value_end_offset"]
        if not 0 <= a < b <= len(data) or b - a != 6 or data[a] != 0x44 or data[b - 1] != 0x2F:
            raise ValueError("Unrecognized calculated offset width.")
        data[a + 1 : b - 1] = bytes(4)
    return sha(bytes(data))


def completed(receipt, identity, target, kind, profile):
    intent = receipt["intent"]
    result = receipt.get("latest_readback") or receipt.get("result") or {}
    if (
        receipt["pending"]
        or intent["target"] != target
        or intent["identity"] != identity
        or intent["change_kind"] != kind
        or intent.get("operation_profile") != profile
        or result.get("status") != "verified"
        or result.get("system_status") != 0
        or result.get("operational") is not True
        or result.get("native_sha256") != intent["native_payload_sha256"]
        or result.get("receipt_id") != intent["id"]
        or result.get("intent_sha256") != intent["evidence_sha256"]
    ):
        raise ValueError("A sampling trial or its original return has no matching verification.")
    return intent, result


def pair(native, target, identity, mode, trial, returned, shape):
    intent, result = completed(trial, identity, target, monitor.KIND, monitor.PROFILE)
    undo, post = completed(returned, identity, target, "application-restore", restore.PROFILE)
    probe = intent["compilation"].get("window_probe", {})
    original_id = intent.get("review_capture_id")
    request = undo["restore_source"]["request"]
    before, original = native.storage.load(request["restore_capture_id"])
    expected = restore.merged(original)[1]
    if (
        probe.get("revision") != 2
        or probe.get("mode") != mode
        or probe.get("controls_outputs") is not False
        or probe.get("window_seconds") != 30
        or probe.get("sample_period_seconds") != 1
        or probe.get("source_period") != "last-completed-second"
        or result["preservation"].get("native_graph_verified") is not True
        or request["restore_capture_id"] != original_id
        or before["id"] != original_id
        or before["evidence_sha256"] != request["restore_snapshot_sha256"]
        or before["identity"] != identity
        or before["target"] != target
        or not before["source_identity_matches"]
        or post["preservation"].get("restore_source_capture_id") != original_id
        or post["preservation"].get("effective_saved_application_values_verified") is not True
        or sha(expected.data) != undo["native_payload_sha256"]
        or application_shape(expected) != shape
    ):
        raise ValueError("Sampling and recovery must refer to this same effective application.")
    monitor.reconstruct(native, intent)
    check = journal.latest(native.storage, intent, observation.selection(intent["compilation"]))
    if not (
        datetime.fromisoformat(result["observed_at"])
        <= datetime.fromisoformat(check["started_at"])
        < datetime.fromisoformat(check["finished_at"])
        <= datetime.fromisoformat(undo["created_at"])
    ):
        raise ValueError("Sampling was not completed between installation and original return.")
    backup, files = native.storage.load(undo["backup_id"])
    if (
        backup["identity"] != identity
        or backup["target"] != target
        or not backup["source_identity_matches"]
        or sha(MoiIdentity(files[3]).data) != intent["native_payload_sha256"]
    ):
        raise ValueError("The original return did not start on the observed diagnostic.")
    return {
        "mode": mode,
        "monitor_receipt": intent["id"],
        "recovery_receipt": undo["id"],
        "observed_at": check["finished_at"],
        "observation_sha256": check["evidence_sha256"],
        "mean_comparisons": check["comparison"]["compared_means"],
    }


def history(native, options, identity, files):
    target = native.target(options)
    station = [
        record
        for record in native.storage.receipts(include_events=False)
        if record["intent"]["target"] == target
    ][:4]
    if len(station) != 4:
        raise ValueError("First verify both full windows and return each to its original program.")
    flow_return, flow, clock_return, clock = station
    if (
        clock["intent"]["id"] != options.clock_receipt
        or flow["intent"]["id"] != options.flow_receipt
        or options.clock_receipt == options.flow_receipt
    ):
        raise ValueError("Select the two most recent full trials and their completed recoveries.")
    shape = application_shape(restore.merged(files)[1])
    return {
        "original_shape": shape,
        "clock": pair(native, target, identity, "clock-30", clock, clock_return, shape),
        "airflow": pair(native, target, identity, "airflow-30", flow, flow_return, shape),
    }
