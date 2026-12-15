"""Bind both successful sampling trials and their recoveries to the current application."""

import math
from datetime import datetime

from . import native_inline_monitor_transfer as monitor
from . import native_snapshot_restore as restore
from . import native_window_log as journal
from . import native_window_observation as observation
from .moi_identity import MoiIdentity, seal, sha


def application_shape(app):
    """For history only, compare every byte except the calculated pressure offset.

    The live transfer still checks the full fresh application and parameters.
    Never copy offsets out of an earlier observation or change a calibration.
    """
    return sha(bytes(_historical_bytes(app)))


def _historical_bytes(app):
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
    return data


def _fan_image(files):
    """Collect only the four stored totals on the independently wired fan points."""
    from .native_parallel_reheat import inspect

    app = restore.merged(files)[1]
    if app.summary()["format_versions"] != {"acs": 62, "dmcs": 62}:
        raise ValueError("Fan cycle history needs the release 62 application and data model.")
    topology = inspect(files)
    rows = restore.records(app)
    counts = restore.current_guard(files)[1]
    data = _historical_bytes(app)
    totals = {}
    for key, cid in (("fan_status", 242), ("fan_command", 239)):
        point = topology["points"][key]
        instance = int(point.split(",")[1])
        record = rows.get((cid << 22) | instance)
        if not record or app.reader.scalar(record, 75) != point:
            raise ValueError("The physical fan identifier does not match the saved counter.")
        item = totals[key] = {"point": point}
        for pid, label in ((15, "changes"), (33, "elapsed")):
            entries = [
                v["value"]
                for v in counts
                if (v["class"], v["instance"], v["property"]) == (cid, instance, pid)
            ]
            if len(entries) != 1:
                raise ValueError("Both fan objects need unique saved counts and elapsed seconds.")
            prop = record["properties"][pid]
            value = entries[0]
            a, b = prop["value_start_offset"], prop["value_end_offset"]
            width = b - a - 2
            if (
                not 0 <= a < b <= len(data)
                or width not in (1, 2, 3, 4)
                or (prop.get("scalar") or {}).get("datatype") != "Unsigned"
                or data[a] != 0x20 + width
                or data[b - 1] != 0x2F
                or int.from_bytes(data[a + 1 : b - 1], "big") != value
            ):
                raise ValueError("Unrecognized fan total encoding in an earlier application.")
            data[a + 1 : b - 1] = bytes(width)
            item[label] = value
    return bytes(data), totals


def fan_runtime(files):
    data, totals = _fan_image(files)
    return sha(data), totals


def _tuning_interval(earlier, returned, later):
    """Explain a difference between historical tests and the current retained program.

    Only the two saved PRAC REALs on an updated tuning block are eligible.
    Compare to the actual verified return. Never use the historical settings as
    transfer input. The fresh-current guard still checks all of today's values.
    """
    if (
        returned is None
        or returned[3] != later[3]
        or returned[11] != later[11]
        or len(returned[12]) != len(later[12])
        or application_shape(restore.merged(earlier)[1])
        != application_shape(restore.merged(returned)[1])
    ):
        raise ValueError("An application change beyond the fan totals requires new observations.")
    old, new = (_fan_image(f)[0] for f in (returned, later))
    if len(old) != len(new):
        raise ValueError("A changed application length needs new observations.")
    old_app, new_app = (restore.merged(f)[1] for f in (returned, later))
    before, after = restore.records(old_app), restore.records(new_app)
    differences = {i for i, (a, b) in enumerate(zip(old, new, strict=True)) if a != b}
    changes = []
    directory = returned[11]
    pos = 0
    while pos < len(directory):
        size = int.from_bytes(directory[pos : pos + 2], "big")
        if size < 12 or pos + size > len(directory):
            raise ValueError("Invalid saved parameter directory in sampling history.")
        entry = directory[pos : pos + size]
        pos += size
        key = int.from_bytes(entry[2:6], "big")
        pid = int.from_bytes(entry[6:8], "big")
        if (
            size != 16
            or key >> 22 != 252
            or pid not in (3414, 3415)
            or entry[8] not in (0x6F, 0xEF)
            or entry[9:12] != b"\x04\x00\xfc"
        ):
            continue
        offset = int.from_bytes(entry[12:14], "big")
        if returned[12][offset : offset + 4] == later[12][offset : offset + 4]:
            continue
        values = []
        spans = []
        for app, objects, files in ((old_app, before, returned), (new_app, after, later)):
            row = objects.get(key)
            if not row or app.reader.scalar(row, 3413) is not True:
                raise ValueError("Saved PRAC history needs an updated tuning block.")
            prop = row["properties"][pid]
            start, end = prop["value_start_offset"], prop["value_end_offset"]
            value = app.reader.scalar(row, pid)
            if (
                app.reader.scalar(row, 75) != f"252,{key & 4194303}"
                or type(value) is not float
                or not math.isfinite(value)
                or value <= 0
                or app.data[start:end] != b"\x44" + files[12][offset : offset + 4] + b"\x2f"
            ):
                raise ValueError("Unverified saved PRAC value in sampling history.")
            values.append(value)
            spans.append((start + 1, end - 1))
        if spans[0] != spans[1]:
            raise ValueError("A moved PRAC field needs new observations.")
        differences.difference_update(range(*spans[0]))
        changes.append(
            {
                "object": f"252,{key & 4194303}",
                "property": pid,
                "returned": values[0],
                "current": values[1],
            }
        )
    if differences or not changes:
        raise ValueError("An application change beyond the fan totals requires new observations.")
    return {
        "updated_prac_parameters": changes,
        "verified_return_sha256": sha(returned[12]),
        "current_saved_sha256": sha(later[12]),
    }


def completed_fan_cycles(earlier, later, *, returned=None):
    """Compare historical observations only. Never alter the live transfer or backup."""
    old_shape, old = fan_runtime(earlier)
    new_shape, new = fan_runtime(later)
    tuning = _tuning_interval(earlier, returned, later) if old_shape != new_shape else {}
    result = {}
    for key, previous in old.items():
        changes = new[key]["changes"] - previous["changes"]
        elapsed = new[key]["elapsed"] - previous["elapsed"]
        if new[key]["point"] != previous["point"] or changes <= 0 or changes % 2 or elapsed <= 0:
            raise ValueError("Both fan counters must show complete cycles with increasing runtime.")
        result[key] = {**new[key], "change_delta": changes, "elapsed_delta": elapsed}
    if result["fan_command"]["change_delta"] != result["fan_status"]["change_delta"]:
        raise ValueError("Fan status and command transition counts do not agree.")
    return {
        **result,
        "cycles": result["fan_command"]["change_delta"] // 2,
        "history_sha256": old_shape,
        **tuning,
    }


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


def measured_return(native, original, intent, result, undo, post):
    """Reopen both verified images before using a corrected fan history as the next baseline."""
    from . import native_parallel_totals as totals

    store = native.storage
    if (
        intent.get("parallel_fan") is not True
        or undo["compilation"].get("fan_monitor_receipt_id") != intent["id"]
        or post["preservation"].get("restored_with_measured_fan_history") is not True
        or post["preservation"].get("restored_application_matches_retained_source") is not False
    ):
        raise ValueError("Select the paired fan diagnostic and its measured return.")

    for leg, readback in ((intent, result), (undo, post)):
        current = leg["compilation"].get("fan_history")
        evidence = readback.get("fan_history_readback")
        if (
            leg.get("fan_history_confirmed") is not True
            or not isinstance(current, dict)
            or not isinstance(evidence, dict)
            or evidence.get("matched") is not True
            or seal(evidence.get("samples")) != seal(current["measurement"]["samples"])
        ):
            raise ValueError("Both fan transfers need matching live counter readbacks.")
        _, files = checked_capture(
            store, readback["verification_capture_id"], intent["identity"], intent["target"]
        )
        preserved = (
            monitor.verify(native, leg, files)
            if leg is intent
            else restore.verify_restore(store, leg, files)
        )
        if preserved != readback["preservation"]:
            raise ValueError("The verified saved fan history or application changed.")
        points, saved, _ = totals.retained(files, intent["identity"])
        rows = current["measurement"]["points"]
        if any(
            rows[key]["object"] != point or rows[key]["live"] != saved[key]
            for key, point in points.items()
        ):
            raise ValueError("The verified saved totals differ from the measured fan history.")

    # The restored graph can differ from the original only by this verified
    # fan history and a controller-calculated flow offset. Check each later
    # interval from the verified return to expose intervening resets.
    return files, completed_fan_cycles(original, files)


def pair(
    native, target, identity, mode, trial, returned, shape, *, combine_clock=False, newer=None
):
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
    ):
        raise ValueError("Sampling and recovery must refer to this same effective application.")
    carried = None
    if any("fan_history" in leg["compilation"] for leg in (intent, undo)):
        original, carried = measured_return(native, original, intent, result, undo, post)
        expected = restore.merged(original)[1]
    elif sha(expected.data) != undo["native_payload_sha256"]:
        raise ValueError("Sampling and recovery must refer to this same effective application.")
    cycles = None
    if application_shape(expected) != shape:
        if newer is None or intent.get("parallel_fan") is not True:
            raise ValueError("Sampling and recovery must refer to this same effective application.")
        if application_shape(restore.merged(newer)[1]) != shape:
            raise ValueError("The next retained application changed.")
        verified_files = None
        if fan_runtime(original)[0] != fan_runtime(newer)[0]:
            _, verified_files = checked_capture(
                native.storage, post["verification_capture_id"], identity, target
            )
            if restore.verify_restore(native.storage, undo, verified_files) != post["preservation"]:
                raise ValueError("The verified return no longer matches its saved settings.")
        cycles = completed_fan_cycles(original, newer, returned=verified_files)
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
        **({"intervening_fan_cycles": cycles} if cycles else {}),
        **({"carried_fan_cycles": carried} if carried else {}),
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
    restore.fresh_current(restored, current_files)
    restore.fresh_current(current_files, files)
    return {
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
    parallel = getattr(options, "parallel_fan", False) is True and not prior
    next_files = None
    clock_shape = shape
    if parallel:
        # Bind each leg in order. A reset between the two returns cannot
        # be hidden by a larger total in the most recent capture.
        _, next_files = native.storage.load(flow["intent"]["review_capture_id"])
        clock_shape = application_shape(restore.merged(next_files)[1])
    trials = {
        "original_shape": shape,
        "clock": pair(
            native,
            target,
            identity,
            "clock-30",
            clock,
            clock_return,
            clock_shape,
            combine_clock=options.combine_clock_observations,
            newer=next_files,
        ),
        "airflow": pair(
            native,
            target,
            identity,
            "airflow-30",
            flow,
            flow_return,
            shape,
            newer=files if parallel else None,
        ),
    }
    if prior:
        trials["recovered_observation"] = recovered(
            native, target, identity, files, trials, history_rows, options
        )
    return trials
