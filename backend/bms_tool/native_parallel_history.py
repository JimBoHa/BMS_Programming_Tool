"""Bind the same four idle fan totals to a diagnostic and its retained return image."""

import re

from . import native_parallel_totals as totals
from . import native_preflight_reads as preflight
from .moi_identity import MoiIdentity, seal, sha
from .native_parallel_cycle_copy import carry
from .native_snapshot_restore import merged

PROFILE = "native-paired-fan-history/1"


UNCHANGED = "native-unchanged-fan-history/1"


def history_classes(record):
    """Derive the complete counter set from the reviewed, captured topology."""
    if record.get("heat_proof") == "fan-command":
        return totals.COMMAND_COUNTERS
    return totals.classes(True)


def unchanged(record):
    """Two complete identical readings, each exactly as saved. No edit."""
    points = record.get("points", {})
    if (
        record.get("status") != "matched"
        or set(points) != set(history_classes(record))
        or not all(
            set(p.get("saved", {})) == set(totals.FIELDS)
            and p["saved"] == p.get("live")
            and all(type(v) is int and 0 <= v <= 0xFFFFFFFF for v in p["saved"].values())
            and p.get("delta") == dict.fromkeys(totals.FIELDS, 0)
            for p in points.values()
        )
    ):
        return False
    return record.get("samples") == [{k: p["saved"] for k, p in points.items()}] * 2


def with_history(image, measurement):
    if not unchanged(measurement):
        return carry(image, measurement["points"])
    from bacpypes3.primitivedata import ObjectIdentifier

    from .native_snapshot_restore import records

    app = MoiIdentity(image)
    items = records(app)
    for name, cid in history_classes(measurement).items():
        point = measurement["points"][name]
        key = (cid << 22) | int(ObjectIdentifier(point["object"])[1])
        if (
            app.reader.errors
            or key not in items
            or app.reader.scalar(items[key], 75) != point["object"]
            or any(
                app.reader.scalar(items[key], pid) != point["saved"][k]
                for k, pid in totals.FIELDS.items()
            )
        ):
            raise ValueError("The unchanged fan record is absent or differs from the saved totals.")
    return image


def checked_history(capture, files, samples, binding):
    """Recreate the prior read-only comparison from the immutable backup and measured pair."""
    include = bool(
        isinstance(samples, list)
        and samples
        and isinstance(samples[0], dict)
        and totals.OCCUPANCY in samples[0]
    )
    relay = bool(include and totals.relay_only(samples[0]))
    points, saved, image = totals.retained(
        files, capture["identity"], include_occupancy=include, command_only=relay
    )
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
    if (evidence["status"] != "live_ahead" and not unchanged(evidence)) or seal(
        evidence
    ) != binding:
        raise ValueError("Fan activity or the selected backup changed. Inspect fan totals again.")
    return evidence


async def measure(
    native, session, capture, files, binding, *, include_occupancy=False, command_only=False
):
    points, _, _ = totals.retained(
        files, capture["identity"], include_occupancy=include_occupancy, command_only=command_only
    )
    missed = []
    with preflight.scope(session, preflight.FAN_TOTALS, missed):
        samples = await totals.sample_pair(native, session, capture["identity"], points)
    return checked_history(capture, files, samples, binding), missed


def same_inputs(history, files):
    """The installed graph must use the same fan hardware. Never reduce any stored total."""
    points, saved, _ = totals.retained(
        files,
        history["identity"],
        include_occupancy=totals.OCCUPANCY in history["points"],
        command_only=history.get("heat_proof") == "fan-command",
    )
    for name, point in points.items():
        row = history["points"][name]
        if point != row["object"] or any(
            value > row["live"][field] for field, value in saved[name].items()
        ):
            raise ValueError("The current fan inputs or totals differ from the reviewed pair.")


def return_scope(storage, receipt_id):
    """Recover the reviewed scope from the selected application, never from a point supplied by a caller."""
    parent = storage.receipt(receipt_id, include_events=False)["intent"]
    measured = parent.get("compilation", {}).get("fan_history", {}).get("measurement", {})
    include = totals.OCCUPANCY in measured.get("points", {})
    relay = parent["compilation"].get("heat_proof") == "fan-command"
    if relay != (measured.get("heat_proof") == "fan-command") or (
        relay and not unchanged(measured)
    ):
        raise ValueError("The installed profile and fan counters differ.")
    return include, relay


def includes_occupancy(storage, receipt_id):
    return return_scope(storage, receipt_id)[0]


def build(capture, files, history, output):
    """Rebuild both images locally. The historical source never changes."""
    binding = seal(history)
    checked = checked_history(capture, files, history["samples"], binding)
    from .native_reheat_60_pilot import identity_matches

    if identity_matches(capture["identity"]) and not unchanged(checked):
        raise ValueError("Release 60 requires two unchanged samples of all six counters.")
    original = merged(files)[0]
    recovery = with_history(original, checked)
    changed = recovery if output == original else with_history(output, checked)
    proof = {
        "profile": UNCHANGED if unchanged(checked) else PROFILE,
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
    same = proof["profile"] == UNCHANGED
    if (
        proof["profile"] not in (PROFILE, UNCHANGED)
        or proof["evidence_sha256"]
        != seal({k: v for k, v in proof.items() if k != "evidence_sha256"})
        or not isinstance(record, dict)
        or record.get("profile") != totals.PROFILE
        or (not same and record.get("status") != "live_ahead")
        or (
            same
            and (
                not unchanged(record)
                or proof["original_sha256"] != proof["recovery_sha256"]
                or proof["original_native_sha256"] != proof["recovery_native_sha256"]
            )
        )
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
        or (proof["result_sha256"] == proof["unadjusted_sha256"]) != same
        or returning != (proof["unadjusted_sha256"] == proof["original_sha256"])
        or returning != (proof["recovery_sha256"] == proof["result_sha256"])
        or returning != (proof["recovery_native_sha256"] == proof["result_native_sha256"])
    ):
        raise ValueError("Fan history is not bound to the selected source and operation.")


async def confirm(native, session, proof):
    """Repeat the measurements at the end of preflight or on the recovered station."""
    recorded = proof["measurement"]
    points = {k: v["object"] for k, v in recorded["points"].items()}
    missed = []
    with preflight.scope(session, preflight.FAN_TOTALS, missed):
        samples = await totals.sample_pair(native, session, recorded["identity"], points)
    if samples != recorded["samples"]:
        raise ValueError("The live fan totals differ from the reviewed history.")
    return {"matched": True, "samples": samples, "missed_reads": missed}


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


def require_unused_fan(graph, samples):
    """Recorded proof contradicts the explicitly selected single-duct installation.

    Missing or zero counts cannot select a profile. The installer must identify
    the equipment independently before choosing the inline option.
    """
    if graph.get("heat_proof") != "inline-unused-fan":
        return
    if (
        graph.get("retained_fan_objects") is not True
        or len(samples) != 2
        or samples[0] != samples[1]
        or any(row.get("fan_status") != {"changes": 0, "seconds": 0} for row in samples)
    ):
        raise ValueError(
            "Verify the installation. A fan with recorded proof cannot use the unused-fan profile."
        )


def grouped_copy(capture, files, sample, out, graph):
    """Add measured counters after reproducing the complete output-free drawing."""
    if (
        graph.get("parallel_fan") is not True
        or graph.get("controls_outputs") is not False
        or graph.get("shadow") is not True
        or graph.get("old_wires_replaced") != 0
        or graph.get("candidate_sha256") != sha(out)
        or (graph.get("heat_proof") == "fan-command") != (sample.get("heat_proof") == "fan-command")
        or any(
            graph["points"].get(name) != sample["points"][name]["object"]
            for name in sample["points"]
            if name != totals.OCCUPANCY
        )
    ):
        raise ValueError("Expected the confirmed output-free parallel observation.")
    if graph.get("heat_proof") == "inline-unused-fan":
        if not unchanged(sample):
            raise ValueError("Confirm all retained totals before selecting unused fan objects.")
        require_unused_fan(graph, sample["samples"])
    changed, evidence = build(capture, files, sample, out)
    return changed, {
        **graph,
        "candidate_sha256": sha(changed),
        "expanded_increase": len(MoiIdentity(changed).data) - len(MoiIdentity(files[3]).data),
        "fan_history": evidence,
    }


def verify_saved(files, identity, proof):
    rows = proof["measurement"]["points"]
    points, saved, _ = totals.retained(
        files,
        identity,
        include_occupancy=totals.OCCUPANCY in rows,
        command_only=proof["measurement"].get("heat_proof") == "fan-command",
    )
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
    if readback.get("matched") is not True or seal(readback.get("samples")) != seal(
        previous["samples"]
    ):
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
            earlier["live"][k] > later["live"][k] for k in totals.FIELDS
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
