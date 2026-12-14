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


def pair(native, target, identity, mode, trial, returned, shape, *, combine_clock=False):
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
    read = journal.paired_clock if combine_clock else journal.latest
    check = read(native.storage, intent, observation.selection(intent["compilation"]))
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
        **({"parallel_fan": True} if intent.get("parallel_fan") is True else {}),
        "monitor_receipt": intent["id"],
        "recovery_receipt": undo["id"],
        "observed_at": check["finished_at"],
        "observation_sha256": check["evidence_sha256"],
        "mean_comparisons": check["comparison"]["compared_means"],
    }


def recovery_matches(options, trials):
    # Earlier drawing-only callers provide the compilation fields without
    # either receipt. They must never accept a proof that uses recovery.
    observation = getattr(options, "prior_observation_receipt", None)
    returned = getattr(options, "prior_return_receipt", None)
    if observation is None and returned is None:
        return "recovered_observation" not in trials
    record = trials.get("recovered_observation")
    return bool(
        observation
        and returned
        and observation != returned
        and options.sampling in ("guarded-second", "alternating-pulses")
        and isinstance(record, dict)
        and record.get("monitor_receipt") == observation
        and record.get("recovery_receipt") == returned
    )


def checked_capture(storage, key, identity, target):
    backup, files = storage.load(key)
    if (
        backup["id"] != key
        or backup["identity"] != identity
        or backup["target"] != target
        or backup.get("source_identity_matches") is not True
        or set(files) != {3, 11, 12}
    ):
        raise ValueError("The prior observation needs a complete capture of this controller.")
    return backup, files


def returned_configuration(restored, current):
    """Compare a verified return with the later capture, never with a pending write.

    A flow primitive can first persist its calculated zero offset after startup.
    Recognize only a single appended Real and its complete directory entry.
    Keep the existing application, directory and value prefixes byte-exact.
    """
    directory = current[11]
    if not (
        current[3] == restored[3]
        and len(directory) == len(restored[11]) + 16
        and directory.startswith(restored[11])
        and len(current[12]) == len(restored[12]) + 5
        and current[12].startswith(restored[12])
    ):
        restore.fresh_current(restored, current)
        return None

    row = directory[-16:]
    oid = int.from_bytes(row[2:6], "big")
    instance = oid & 4194303
    if (
        int.from_bytes(row[:2], "big") != len(row)
        or oid >> 22 != 570
        or int.from_bytes(row[6:8], "big") != 3506
        or row[8:10] != b"\x6f\x04"
        or int.from_bytes(row[10:12], "big") != 570
        or int.from_bytes(row[12:14], "big") != len(restored[12])
    ):
        raise ValueError("Unexpected saved entry after the verified application return.")

    # Parse both complete directories. This checks selectors, bounds, checksum,
    # native property types and the finite saved value before inspecting it.
    _, before, prior, _, _ = restore.merged(restored)
    _, after, latest, _, _ = restore.merged(current)
    selector = {"class": 570, "instance": instance, "property": 3506}
    if (
        len(latest.parameters) != len(prior.parameters) + 1
        or latest.parameters[:-1] != prior.parameters
        or not selector.items() <= latest.parameters[-1].items()
        or latest.parameters[-1].get("added")
        or application_shape(before) != application_shape(after)
    ):
        raise ValueError("The saved offset does not match the original flow primitive.")
    values = []
    for app in (before, after):
        record = restore.records(app).get(oid)
        if (
            record is None
            or app.reader.scalar(record, 75) != f"570,{instance}"
            or 3506 not in record["properties"]
        ):
            raise ValueError("The calculated offset needs an existing local flow primitive.")
        values.append(app.reader.scalar(record, 3506))
    return {**selector, "previous": values[0], "current": values[1]}


def recovered(native, target, identity, files, trials, station, options):
    """Recheck one output-free installation and its exact verified return."""
    from . import native_inline_grouped as grouped

    recovery, observed, last_trial = station[:3]
    intent, result = completed(observed, identity, target, grouped.KIND, grouped.PROFILE)
    undo, post = completed(recovery, identity, target, "application-restore", restore.PROFILE)
    _, last = completed(last_trial, identity, target, "application-restore", restore.PROFILE)
    req = intent["grouped_request"]
    request = undo["restore_source"]["request"]
    if (
        req.get("sampling", "completed-second") != "completed-second"
        or intent["compilation"]["sampling_proof"] != trials
        or intent["compilation"]["controls_outputs"] is not False
        or not (
            datetime.fromisoformat(last["observed_at"])
            <= datetime.fromisoformat(intent["created_at"])
            <= datetime.fromisoformat(result["observed_at"])
            <= datetime.fromisoformat(undo["created_at"])
            <= datetime.fromisoformat(post["observed_at"])
        )
        or request["restore_capture_id"] != intent["review_capture_id"]
        or request["restore_capture_id"] != req["capture_id"]
    ):
        raise ValueError(
            "The prior observation did not follow these trials and return to its original."
        )
    store = native.storage
    source, original = checked_capture(store, req["capture_id"], identity, target)
    current, current_files = checked_capture(store, options.capture_id, identity, target)
    if (
        source["evidence_sha256"] != req["snapshot_sha256"]
        or source["evidence_sha256"] != request["restore_snapshot_sha256"]
        or sha(restore.merged(original)[1].data) != undo["native_payload_sha256"]
        or current["evidence_sha256"] != options.snapshot_sha256
        or options.capture_id in (req["capture_id"], post["verification_capture_id"])
        or not (
            datetime.fromisoformat(last["observed_at"])
            <= datetime.fromisoformat(source["captured_at"])
            <= datetime.fromisoformat(intent["created_at"])
        )
        or datetime.fromisoformat(current["captured_at"])
        < datetime.fromisoformat(post["observed_at"])
    ):
        raise ValueError("The prior observation return identifies a different original.")
    _, start = checked_capture(store, intent["backup_id"], identity, target)
    restore.fresh_current(original, start)
    _, installed = checked_capture(store, result["verification_capture_id"], identity, target)
    _, before_return = checked_capture(store, undo["backup_id"], identity, target)
    _, restored = checked_capture(store, post["verification_capture_id"], identity, target)
    if (
        grouped.verify(native, intent, installed) != result["preservation"]
        or sha(MoiIdentity(before_return[3]).data) != intent["native_payload_sha256"]
        or restore.verify_restore(store, undo, restored) != post["preservation"]
    ):
        raise ValueError("The prior observation or its recovery failed independent readback.")
    restore.fresh_current(installed, before_return)
    offset = returned_configuration(restored, current_files)
    restore.fresh_current(current_files, files)
    return {
        **({"saved_flow_offset": offset} if offset else {}),
        "monitor_receipt": intent["id"],
        "recovery_receipt": undo["id"],
        "observation_intent_sha256": intent["evidence_sha256"],
        "recovery_intent_sha256": undo["evidence_sha256"],
        "observation_readback_sha256": result["evidence_sha256"],
        "recovery_readback_sha256": post["evidence_sha256"],
    }


def history(native, options, identity, files):
    target = native.target(options)
    prior = (
        options.prior_observation_receipt is not None or options.prior_return_receipt is not None
    )
    station = [
        record
        for record in native.storage.receipts(include_events=False)
        if record["intent"]["target"] == target
        or (prior and record["intent"].get("identity") == identity)
    ][:6]
    history_rows = station
    if prior:
        if (
            len(station) != 6
            or options.sampling not in ("guarded-second", "alternating-pulses")
            or station[0]["intent"]["id"] != options.prior_return_receipt
            or station[1]["intent"]["id"] != options.prior_observation_receipt
            or len({r["intent"]["id"] for r in station}) != 6
            or any(r["intent"]["connector_config"] != native.bacnet.config for r in station)
        ):
            raise ValueError("Select the prior observation and its immediate verified return.")
        station = station[2:]
    else:
        station = station[:4]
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
    trials = {
        "original_shape": shape,
        "clock": pair(
            native,
            target,
            identity,
            "clock-30",
            clock,
            clock_return,
            shape,
            combine_clock=options.combine_clock_observations,
        ),
        "airflow": pair(native, target, identity, "airflow-30", flow, flow_return, shape),
    }
    if prior:
        trials["recovered_observation"] = recovered(
            native, target, identity, files, trials, history_rows, options
        )
    return trials
