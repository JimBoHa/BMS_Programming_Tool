"""Verify an interrupted historical restore followed by a single complete restart.

Keep the original uncertain outcome intact. Only independent evidence produced
after the recovered installation can qualify its existing elapsed counter.
"""

import re

from . import native_interrupted_restore as recovery
from .moi_identity import MoiIdentity, seal, sha
from .native_elapsed_checkpoint import CHECKPOINT_MODELS, confirmed_source


def _ack(events, index, phase, target, prefix):
    sent, received = events[index : index + 2]
    tx, rx = sent["detail"], received["detail"]
    invoke = tx.get("invoke_id")
    if (
        sent["stage"] != prefix + "dispatch-" + phase
        or received["stage"] != prefix + "ack-" + phase
        or type(invoke) is not int
        or not 0 <= invoke <= 255
        or tx.get("service") != 20
        or rx.get("service") != 20
        or type(rx.get("invoke_id")) is not int
        or rx["invoke_id"] != invoke
        or rx.get("source") != target["address"]
        or rx.get("response_apdu_hex") != bytes([0x20, invoke, 20]).hex()
    ):
        raise ValueError("The recovery acknowledgement does not match its dispatch.")


def after_restart(events, target, payload, chunk, *, prefix):
    """Require an ordered stream from byte zero, both acks and an operational restart."""
    if (
        prefix not in (recovery.PREFIX, "failed-start-", "valve-repair-")
        or type(chunk) is not int
        or not 32 <= chunk <= 384
    ):
        raise ValueError("Unrecognized recovery stream.")
    count = (len(payload) + chunk - 1) // chunk
    end = 4 + count
    if len(events) < end + 4:
        raise ValueError("Incomplete recovery journal.")
    _ack(events, 0, "start-restore", target, prefix)
    if [e["stage"] for e in events[2:4]] != [
        prefix + "restore-preparation-start",
        prefix + "restore-preparation-finished",
    ]:
        raise ValueError("Incomplete restore preparation.")
    for i, event in enumerate(events[4:end]):
        block = event["detail"]
        data = payload[i * chunk : (i + 1) * chunk]
        if (
            event["stage"] != prefix + "dispatch-application-block"
            or block.get("service") != 7
            or block.get("file") != 3
            or type(block.get("offset")) is not int
            or block["offset"] != i * chunk
            or block.get("bytes") != len(data)
            or block.get("payload_sha256") != sha(data)
        ):
            raise ValueError("The recovery stream does not match the complete retained file.")
    if events[end]["stage"] != prefix + "application-file-acknowledged" or events[end][
        "detail"
    ] != {"file": 3, "bytes": len(payload), "sha256": sha(payload)}:
        raise ValueError("Missing exact recovery file acknowledgement.")
    _ack(events, end + 1, "end-restore", target, prefix)
    i = end + 3
    while i < len(events) and events[i]["stage"] == "restore-readiness-read":
        i += 1
    ready = events[i - 1]["detail"]
    if (
        i == end + 3
        or ready.get("identity_status") != "verified_new"
        or type(ready.get("system_status")) is not int
        or ready.get("system_status") != 0
    ):
        raise ValueError("Select a completed recovery with only post-start readbacks.")
    return events[i:]


def _completed(events, target, payload, chunk):
    rest = after_restart(events, target, payload, chunk, prefix=recovery.PREFIX)
    if any(e["stage"] != "readback" for e in rest):
        raise ValueError("Select a completed recovery with only post-start readbacks.")
    return [e["detail"] for e in rest]


def recovered_source(native, options, record):
    events = record["events"]
    markers = [i for i, e in enumerate(events) if e["stage"] == "interrupted-recovery-intent"]
    identity = record["intent"]["identity"]
    if (
        options.verify_recovered_restore is not True
        or len(markers) != 1
        or identity["model-name"] not in CHECKPOINT_MODELS
        or options.expected_firmware not in ("6.2.2.6", "6.2.0.1054")
        or identity["firmware-revision"] != options.expected_firmware
        or any(e["receipt_id"] != options.receipt_id for e in events)
    ):
        raise ValueError("Select one recovered historical restore on the exact installed firmware.")
    index = markers[0]
    intent, tip, payload, chunk, sizes = recovery.interrupted_record(
        native, options, {**record, "events": events[:index]}
    )
    marker = events[index]["detail"]
    n = marker.get("partial_bytes")
    if type(n) is not int or n not in sizes:
        raise ValueError("Invalid recovery prefix length.")
    binding = recovery.recovery_binding(intent, tip, payload, payload[:n])
    if (
        marker.get("application_transfer_confirmed") is not True
        or marker.get("identical_restart_confirmed") is not True
        or not isinstance(marker.get("review_sha256"), str)
        or not isinstance(marker.get("operation_id"), str)
        or not re.fullmatch("[0-9a-f]{64}", marker.get("review_sha256", ""))
        or not re.fullmatch("[A-Za-z0-9_-]{8,80}", marker.get("operation_id", ""))
        or seal({key: marker.get(key) for key in binding}) != seal(binding)
        or sha(MoiIdentity(payload).data) != intent["native_payload_sha256"]
    ):
        raise ValueError("The reviewed interrupted prefix or recovery identity changed.")
    reads = _completed(events[index + 1 :], intent["target"], payload, chunk)
    if (
        len(reads) < 2
        or reads[-1] != record["latest_readback"]
        or any(
            r.get("returned_image")
            or r.get("expected_native_sha256") != intent["native_payload_sha256"]
            for r in reads[-2:]
        )
    ):
        raise ValueError("Verify the same elapsed discrepancy twice after recovery.")
    return confirmed_source(
        native,
        intent,
        events[-1],
        reads[-2:],
        reads[-1].get("counter_readback") or {},
        payload,
        installed=True,
    )
