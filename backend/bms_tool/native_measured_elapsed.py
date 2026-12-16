"""Bind a zero slot to the six measured totals of an installed parallel drawing."""

from bacpypes3.primitivedata import ObjectIdentifier

from . import native_monitor_return as recovery
from . import native_parallel_history as history
from . import native_parallel_totals as totals
from .native_snapshot_restore import current_guard


def measured(intent, evidence, obj, seconds):
    proof = intent.get("compilation", {}).get("fan_history")
    if (
        intent.get("change_kind") not in ("inline-grouped-observation", "inline-grouped-valve")
        or intent["compilation"].get("parallel_fan") is not True
        or not isinstance(proof, dict)
        or proof.get("evidence_sha256") != evidence
        or proof.get("result_native_sha256") != intent["native_payload_sha256"]
        or proof.get("result_sha256") != intent["payload_sha256"]
    ):
        raise ValueError("Select the measured history of the installed parallel drawing.")
    measurement = proof["measurement"]
    rows = measurement["points"]
    history.confirm_recorded(intent, proof)
    if set(rows) != set(totals.classes(True)):
        raise ValueError("Require both fan points and temporary occupancy.")
    point = rows[totals.OCCUPANCY]
    if (
        point["object"] != obj
        or point["live"]["seconds"] != seconds
        or type(seconds) is not int
        or seconds <= 0
        or point["saved"]["seconds"] > seconds
        or (point["saved"]["seconds"] == seconds and not totals.fan_cycles_only(rows))
    ):
        raise ValueError("The verified temporary occupancy timer differs.")
    return proof


def saved_values(files, rows, *, before):
    """The only allowed missing total is the inactive binary value's elapsed time."""
    entries = current_guard(files)[1]
    for key, cid in totals.classes(True).items():
        row = rows[key]
        instance = int(ObjectIdentifier(row["object"])[1])
        for field, pid in totals.FIELDS.items():
            wanted = row["saved" if before else "live"][field]
            if not before and key == totals.OCCUPANCY and pid == 33:
                wanted = 0
            values = [
                p["value"]
                for p in entries
                if (p["class"], p["instance"], p["property"]) == (cid, instance, pid)
            ]
            if values != [wanted]:
                raise ValueError("The retained fan or temporary occupancy totals differ.")


def verify(native, intent, initial, recalls, *, evidence, obj, seconds):
    proof = measured(intent, evidence, obj, seconds)
    meta, source = recovery.captured(native, intent, intent["review_capture_id"])
    history.validate(
        proof,
        intent["target"],
        intent["identity"],
        meta["id"],
        meta["evidence_sha256"],
        returning=False,
    )
    recorded = proof["measurement"]
    check = history.checked_history(meta, source, recorded["samples"], proof["copy_binding_sha256"])
    if check != recorded or source[3] != initial[3]:
        raise ValueError("The original parallel program or history changed.")
    saved_values(initial, recorded["points"], before=True)
    for read in recalls:
        _, files = recovery.captured(native, intent, read["verification_capture_id"])
        saved_values(files, recorded["points"], before=False)


async def recheck(native, session, intent, counter, state, evidence):
    proof = measured(intent, evidence, counter["object"], counter["seconds"])
    occupancy = proof["measurement"]["points"][totals.OCCUPANCY]
    if counter["name"] != "ZN-TOCC" or state["change_count"] != occupancy["live"]["changes"]:
        raise ValueError("The measured occupancy state count or name changed.")
    await history.confirm(native, session, proof)
