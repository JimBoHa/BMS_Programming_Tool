"""Bind the same four idle fan totals to a diagnostic and its retained return image."""

import re
from datetime import datetime

from . import native_parallel_totals as totals
from . import native_preflight_reads as preflight
from .moi_identity import MoiIdentity, seal, sha
from .native_parallel_cycle_copy import carry
from .native_snapshot_restore import merged

PROFILE = "native-paired-fan-history/1"


def checked_history(capture, files, samples, binding):
    """Recreate the prior read-only comparison from the immutable backup and measured pair."""
    include = bool(
        isinstance(samples, list)
        and samples
        and isinstance(samples[0], dict)
        and totals.OCCUPANCY in samples[0]
    )
    points, saved, image = totals.retained(files, capture["identity"], include_occupancy=include)
    if not (
        isinstance(samples, list)
        and len(samples) == 2
        and all(
            isinstance(sample, dict)
            and sample.keys() == points.keys()
            and all(
                isinstance(row, dict)
                and row.keys() == totals.FIELDS.keys()
                and all(type(v) is int and 0 <= v <= 0xFFFFFFFF for v in row.values())
                for row in sample.values()
            )
            for sample in samples
        )
    ):
        raise ValueError("Expected two complete measured fan counter samples.")
    evidence = totals.compare_capture(capture, files, points, saved, image, samples)
    if evidence["status"] != "live_ahead" or seal(evidence) != binding:
        raise ValueError("Fan activity or the selected backup changed. Inspect fan totals again.")
    return evidence


async def measure(native, session, capture, files, binding, *, include_occupancy=False):
    points, _, _ = totals.retained(files, capture["identity"], include_occupancy=include_occupancy)
    missed = []
    with preflight.scope(session, preflight.FAN_TOTALS, missed):
        samples = await totals.sample_pair(native, session, capture["identity"], points)
    return checked_history(capture, files, samples, binding), missed


def same_inputs(history, files):
    """The installed graph must use the same fan hardware. Never reduce any stored total."""
    points, saved, _ = totals.retained(
        files, history["identity"], include_occupancy=totals.OCCUPANCY in history["points"]
    )
    for name, point in points.items():
        row = history["points"][name]
        if point != row["object"] or any(
            value > row["live"][field] for field, value in saved[name].items()
        ):
            raise ValueError("The current fan inputs or totals differ from the reviewed pair.")


def includes_occupancy(storage, receipt_id):
    """Recover the reviewed scope from the selected application, never from a point supplied by a caller."""
    parent = storage.receipt(receipt_id, include_events=False)["intent"]
    measured = parent.get("compilation", {}).get("fan_history", {}).get("measurement", {})
    return totals.OCCUPANCY in measured.get("points", {})


def build(capture, files, history, output):
    """Rebuild both images locally. The historical source never changes."""
    binding = seal(history)
    checked = checked_history(capture, files, history["samples"], binding)
    original = merged(files)[0]
    recovery = carry(original, checked["points"])
    changed = recovery if output == original else carry(output, checked["points"])
    proof = {
        "profile": PROFILE,
        "measurement": checked,
        "copy_binding_sha256": binding,
        "original_sha256": sha(original),
        "original_native_sha256": sha(MoiIdentity(original).data),
        "recovery_sha256": sha(recovery),
        "recovery_native_sha256": sha(MoiIdentity(recovery).data),
        "unadjusted_sha256": sha(output),
        "result_sha256": sha(changed),
        "result_native_sha256": sha(MoiIdentity(changed).data),
    }
    return changed, {**proof, "evidence_sha256": seal(proof)}


def original(storage, request):
    from .native_backup_records import NativeBackupRecords

    return NativeBackupRecords(storage).load_files(
        {
            "capture_id": request["restore_capture_id"],
            "snapshot_sha256": request["restore_snapshot_sha256"],
        }
    )


def validate(proof, target, identity, capture_id, snapshot, *, returning):
    """Check the closed ledger shape without turning a receipt into a new review."""
    if not isinstance(proof, dict) or set(proof) != {
        "profile",
        "measurement",
        "copy_binding_sha256",
        "original_sha256",
        "original_native_sha256",
        "recovery_sha256",
        "recovery_native_sha256",
        "unadjusted_sha256",
        "result_sha256",
        "result_native_sha256",
        "evidence_sha256",
    }:
        raise ValueError("Incomplete fan history evidence.")
    for key, value in proof.items():
        if key.endswith("_sha256") and (
            not isinstance(value, str) or re.fullmatch(r"[a-f0-9]{64}", value) is None
        ):
            raise ValueError("Invalid paired fan image digest.")
    record = proof["measurement"]
    if (
        proof["profile"] != PROFILE
        or proof["evidence_sha256"]
        != seal({k: v for k, v in proof.items() if k != "evidence_sha256"})
        or not isinstance(record, dict)
        or record.get("profile") != totals.PROFILE
        or record.get("status") != "live_ahead"
        or record.get("authorizes_transfer") is not False
        or record.get("read_only") is not True
        or type(record.get("device_writes")) is not int
        or record.get("device_writes") != 0
        or record.get("target") != target
        or record.get("identity") != identity
        or record.get("capture_id") != capture_id
        or record.get("snapshot_sha256") != snapshot
        or record.get("effective_sha256") != proof["original_native_sha256"]
        or proof["copy_binding_sha256"] != seal(record)
        or proof["result_sha256"] == proof["unadjusted_sha256"]
        or returning != (proof["unadjusted_sha256"] == proof["original_sha256"])
        or returning != (proof["recovery_sha256"] == proof["result_sha256"])
        or returning != (proof["recovery_native_sha256"] == proof["result_native_sha256"])
    ):
        raise ValueError("Fan history is not bound to the selected source and operation.")


async def confirm(native, session, proof, *, installed=None):
    """Repeat the measurements at the end of preflight or on the recovered station."""
    recorded = proof["measurement"]
    points = {k: v["object"] for k, v in recorded["points"].items()}
    missed = []
    with preflight.scope(session, preflight.FAN_TOTALS, missed):
        samples = await totals.sample_pair(native, session, recorded["identity"], points)
    if samples != recorded["samples"]:
        if installed is None:
            raise ValueError("The live fan totals differ from the reviewed history.")
        intent, files, observed_at = installed
        receipt = native.storage.receipt(intent["id"])
        if receipt["intent"] != intent or not receipt["pending"]:
            raise ValueError("Select the same pending grouped installation.")
        verify_saved(files, intent["identity"], proof)
        change = subsequent_cycles(receipt, proof, samples, observed_at)
        return {
            "matched": False,
            "saved_matches_review": True,
            "subsequent_cycles": change,
            "samples": samples,
            "missed_reads": missed,
        }
    return {"matched": True, "samples": samples, "missed_reads": missed}


def subsequent_cycles(receipt, proof, samples, observed_at):
    """Acknowledge later activity only after an independently verified timer checkpoint."""
    intent = receipt["intent"]
    history = proof["measurement"]
    expected = history["samples"]
    initial = receipt.get("result") or {}
    timer = initial.get("counter_readback") or {}
    events = receipt["events"]
    stages = [e["stage"] for e in events]
    required = [
        "application-file-acknowledged",
        "ack-end-restore",
        "elapsed-checkpoint-intent",
        "elapsed-checkpoint-ack",
    ]
    if (
        intent["change_kind"] not in ("inline-grouped-observation", "inline-grouped-valve")
        or intent["compilation"].get("parallel_fan") is not True
        or intent["compilation"].get("fan_history") != proof
        or intent.get("fan_history_confirmed") is not True
        or intent["fan_history_preflight"].get("matched") is not True
        or intent["fan_history_preflight"].get("samples") != expected
        or initial.get("status") != "unknown"
        or initial.get("protocol_accepted") is not True
        or initial.get("operational") is not True
        or initial.get("native_sha256") != intent["native_payload_sha256"]
        or (initial.get("readback") or {}).get("identity") != intent["identity"]
        or timer.get("status") != "live_matches_application"
        or timer.get("property") != 33
        or timer.get("saved_seconds") != 0
        or not timer.get("live_seconds")
        or timer["live_seconds"] != timer.get("application_seconds")
        or any(stages.count(k) != 1 for k in required)
        or [k for k in stages if k in required] != required
        or any(e["receipt_id"] != intent["id"] for e in events)
    ):
        raise ValueError("The live fan totals differ without an acknowledged elapsed checkpoint.")
    idx = stages.index("elapsed-checkpoint-intent")
    checkpoint = events[idx]["detail"]
    ack = events[idx + 1]
    if (
        ack["stage"] != required[-1]
        or ack["detail"]["invoke_id"] != checkpoint["invoke_id"]
        or checkpoint["identity"] != intent["identity"]
        or checkpoint["target"] != intent["target"]
        or checkpoint["intent_sha256"] != intent["evidence_sha256"]
        or checkpoint["image"] != "installed"
        or checkpoint["property"] != 33
        or checkpoint["counter"]["name"] != "ZN-TOCC"
        or checkpoint["counter"]["object"] != timer["object"]
        or checkpoint["counter"]["seconds"] != timer["live_seconds"]
    ):
        raise ValueError("The elapsed checkpoint differs from its installed source.")
    window = (
        datetime.fromisoformat(observed_at) - datetime.fromisoformat(initial["observed_at"])
    ).total_seconds()
    if (
        not 0 < window <= 86400
        or not all(
            isinstance(group, list)
            and len(group) == 2
            and group[0] == group[1]
            and isinstance(group[0], dict)
            and group[0].keys() == totals.POINTS.keys()
            for group in (expected, samples)
        )
        or any(
            not isinstance(row, dict)
            or row.keys() != totals.FIELDS.keys()
            or any(type(v) is not int or not 0 <= v <= 0xFFFFFFFF for v in row.values())
            for sample in [*expected, *samples]
            for row in sample.values()
        )
    ):
        raise ValueError("Require two stable idle fan samples within the checkpoint interval.")
    change = {
        key: {field: samples[0][key][field] - expected[0][key][field] for field in totals.FIELDS}
        for key in totals.POINTS
    }
    command, proof_delta = change["fan_command"], change["fan_status"]
    edges = command["changes"]
    if (
        edges <= 0
        or edges % 2
        or edges != proof_delta["changes"]
        or not all(0 < item["seconds"] <= window + 5 for item in change.values())
        or abs(command["seconds"] - proof_delta["seconds"]) > 5 * (edges // 2)
    ):
        raise ValueError("The live fan totals differ beyond complete paired cycles.")
    return {
        "cycles": edges // 2,
        "delta": change,
        "observed_at": observed_at,
        "checkpoint_sha256": seal(events[idx]),
        "history_sha256": proof["evidence_sha256"],
    }


def install(capture, files, measurement, out, compilation):
    if (
        compilation.get("parallel_fan") is not True
        or compilation.get("window_probe", {}).get("mode") not in ("airflow-30", "clock-30")
        or compilation["window_probe"].get("controls_outputs") is not False
        or compilation.get("native_edited_sha256") != sha(MoiIdentity(out).data)
    ):
        raise ValueError(
            "Select a parallel fan timing or airflow observation without output edits."
        )
    result, proof = build(capture, files, measurement, out)
    return result, {
        **compilation,
        "native_edited_sha256": proof["result_native_sha256"],
        "fan_history": proof,
    }


def monitor(body, capture, files, out, compilation):
    proof = body["compilation"].get("fan_history")
    if proof is None and "fan_history" not in body["compilation"]:
        return out, compilation
    capture_id = body.get("capture_id", body.get("review_capture_id"))
    validate(
        proof,
        body["target"],
        body["identity"],
        capture_id,
        capture["evidence_sha256"],
        returning=False,
    )
    if (
        capture_id != capture["id"]
        or proof["result_sha256"] != body["payload_sha256"]
        or proof["result_native_sha256"] != body["compilation"]["native_edited_sha256"]
    ):
        raise ValueError("The monitor fan history source changed.")
    result, report = install(capture, files, proof["measurement"], out, compilation)
    if report["fan_history"] != proof:
        raise ValueError("The reviewed fan totals or the diagnostic and return images changed.")
    return result, report


def grouped_copy(capture, files, sample, out, graph):
    """Add measured counters after reproducing the complete output-free drawing."""
    if (
        graph.get("parallel_fan") is not True
        or graph.get("controls_outputs") is not False
        or graph.get("shadow") is not True
        or graph.get("old_wires_replaced") != 0
        or graph.get("candidate_sha256") != sha(out)
        or any(graph["points"][name] != sample["points"][name]["object"] for name in totals.POINTS)
    ):
        raise ValueError("Expected the confirmed output-free parallel observation.")
    changed, evidence = build(capture, files, sample, out)
    return changed, {
        **graph,
        "candidate_sha256": sha(changed),
        "expanded_increase": len(MoiIdentity(changed).data) - len(MoiIdentity(files[3]).data),
        "fan_history": evidence,
    }


def verify_saved(files, identity, proof):
    rows = proof["measurement"]["points"]
    points, saved, _ = totals.retained(files, identity, include_occupancy=totals.OCCUPANCY in rows)
    if any(
        rows[key]["object"] != point or rows[key]["live"] != saved[key]
        for key, point in points.items()
    ):
        raise ValueError("The saved fan totals differ from the reviewed measurements.")


def return_image(storage, desired, current, monitor_id, observed, output):
    """Accept only the paired return of a verified, still-installed diagnostic."""
    from . import native_inline_grouped as group
    from . import native_inline_grouped_valve as valve
    from . import native_inline_monitor_transfer as monitor
    from . import native_parallel_valve_history as activation

    receipt = storage.receipt(monitor_id, include_events=False)
    parent = receipt["intent"]
    grouped = parent.get("change_kind") == group.KIND
    connected = parent.get("change_kind") == valve.KIND
    operation = valve if connected else group if grouped else monitor
    selection = (
        parent.get("valve_request", {})
        if connected
        else parent.get("grouped_request", {})
        if grouped
        else parent
    )
    state = receipt.get("latest_readback") or receipt["result"] or {}
    capture, original_files = original(storage, desired["request"])
    if (
        receipt["pending"]
        or state.get("status") != "verified"
        or state.get("operational") is not True
        or parent.get("id") != monitor_id
        or parent.get("change_kind") != operation.KIND
        or parent.get("identity") != desired["identity"]
        or parent.get("target") != capture["target"]
        or (
            activation.parent_capture(storage, parent)
            if connected
            else parent.get("review_capture_id")
        )
        != capture["id"]
        or parent.get("fan_history_confirmed") is not True
        or selection.get("parallel_fan") is not True
    ):
        raise ValueError("Select the verified fan diagnostic and its own original backup.")
    installed = (
        activation.installed(storage, parent, state)
        if connected
        else operation.reconstruct_stored(storage, parent)
    )
    if grouped and (
        state.get("native_sha256") != parent["native_payload_sha256"]
        or state.get("receipt_id") != monitor_id
        or state.get("preservation", {}).get("existing_control_connections_preserved") is not True
        or state["preservation"].get("controls_outputs") is not False
    ):
        raise ValueError("Verify the grouped drawing and its original connections before return.")
    if MoiIdentity(installed).data != MoiIdentity(current[3]).data:
        raise ValueError("The selected fan diagnostic is no longer installed.")
    previous = parent["compilation"]["fan_history"]["measurement"]
    readback = state.get("fan_history_readback") or {}
    if "subsequent_cycles" in readback:
        counters = readback.get("samples")
        confirmed = subsequent_cycles(
            receipt, parent["compilation"]["fan_history"], counters, state["observed_at"]
        )
        if (
            readback.get("matched") is not False
            or readback.get("saved_matches_review") is not True
            or readback["subsequent_cycles"] != confirmed
        ):
            raise ValueError("The later fan cycle evidence differs from the verified installation.")
    else:
        counters = previous["samples"]
        if readback.get("matched") is not True or seal(readback.get("samples")) != seal(counters):
            raise ValueError("The installed diagnostic has no matching live fan history readback.")
    checked = checked_history(capture, original_files, observed["samples"], seal(observed))
    if connected:
        activation.verify_counters(current, {"measurement": checked}, restoring=True)
    else:
        same_inputs(checked, current)
    if previous["points"].keys() != checked["points"].keys():
        raise ValueError("The original return must preserve all previously confirmed counters.")
    for name, earlier in previous["points"].items():
        later = checked["points"][name]
        if earlier["object"] != later["object"] or any(
            counters[-1][name][k] > later["live"][k] for k in totals.FIELDS
        ):
            raise ValueError("The recorded fan history moved backwards after installation.")
    return build(capture, original_files, checked, output)


def restore_binding(body, desired):
    """Bind the extra four runtime values separately from the original backup."""
    c = body["compilation"]
    request = desired["request"]
    h = c["fan_history"]
    validate(
        h,
        body["target"],
        body["identity"],
        request["restore_capture_id"],
        request["restore_snapshot_sha256"],
        returning=True,
    )
    if (
        h["original_sha256"] != desired["compilation"]["compiled_sha256"]
        or h["original_native_sha256"] != desired["compilation"]["compiled_native_sha256"]
        or h["result_sha256"] != c["compiled_sha256"]
        or h["result_native_sha256"] != c["compiled_native_sha256"]
        or h["result_native_sha256"] != c["difference"]["restored_native_sha256"]
    ):
        raise ValueError("The measured fan history or historical return image changed.")
    if "backup_id" in body:
        confirm_recorded(body, h)


def confirm_recorded(body, proof):
    evidence = body.get("fan_history_preflight")
    if (
        body.get("fan_history_confirmed") is not True
        or not isinstance(evidence, dict)
        or evidence.get("matched") is not True
        or seal(evidence.get("samples")) != seal(proof["measurement"]["samples"])
        or set(evidence) != {"matched", "samples", "missed_reads"}
        or not isinstance(evidence["missed_reads"], list)
    ):
        raise ValueError("The measured fan history confirmation is missing or different.")
