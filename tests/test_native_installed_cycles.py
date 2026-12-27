"""Read-only reconciliation with synthetic timer and paired fan history."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from bms_tool import native_parallel_history as history

from .test_native_applications import native_link as native_link  # noqa: F401


def scenario():
    prior = {k: {"changes": 12, "seconds": 500} for k in history.totals.POINTS}
    after = {k: {"changes": 14, "seconds": 540 + i} for i, k in enumerate(prior)}
    samples = [deepcopy(after), deepcopy(after)]
    baseline = [deepcopy(prior), deepcopy(prior)]
    proof = {
        "measurement": {
            "samples": baseline,
            "identity": {},
            "points": {k: {"object": k} for k in prior},
        },
        "evidence_sha256": "c" * 64,
    }
    intent = {
        "id": "example",
        "change_kind": "inline-grouped-valve",
        "compilation": {"parallel_fan": True, "fan_history": proof},
        "identity": {"model-name": "Synthetic"},
        "target": {"address": "test"},
        "native_payload_sha256": "a" * 64,
        "evidence_sha256": "b" * 64,
        "fan_history_confirmed": True,
        "fan_history_preflight": {"matched": True, "samples": baseline},
    }
    initial = {
        "status": "unknown",
        "operational": True,
        "protocol_accepted": True,
        "native_sha256": intent["native_payload_sha256"],
        "readback": {"identity": intent["identity"]},
        "observed_at": "2020-01-01T10:00:00+00:00",
        "counter_readback": {
            "status": "live_matches_application",
            "object": "binary-value,9",
            "property": 33,
            "live_seconds": 45,
            "application_seconds": 45,
            "saved_seconds": 0,
        },
    }
    events = [
        dict(stage=k, receipt_id="example", detail={})
        for k in (
            "application-file-acknowledged",
            "ack-end-restore",
            "elapsed-checkpoint-intent",
            "elapsed-checkpoint-ack",
        )
    ]
    events[2]["detail"] = {
        "invoke_id": 41,
        "identity": intent["identity"],
        "target": intent["target"],
        "intent_sha256": intent["evidence_sha256"],
        "image": "installed",
        "property": 33,
        "counter": {"name": "ZN-TOCC", "object": "binary-value,9", "seconds": 45},
    }
    events[3]["detail"]["invoke_id"] = 41
    receipt = {"intent": intent, "result": initial, "pending": True, "events": events}
    return receipt, proof, samples, "2020-01-01T10:01:00+00:00"


@pytest.mark.parametrize("kind", ["inline-grouped-valve", "inline-grouped-observation"])
async def test_only_post_install_verification_can_record_complete_cycles(monkeypatch, kind):
    receipt, proof, samples, at = scenario()
    intent = receipt["intent"]
    intent["change_kind"] = kind
    saved = []
    native = SimpleNamespace(storage=SimpleNamespace(receipt=lambda key: receipt))

    async def read(*args):
        return samples

    monkeypatch.setattr(history.totals, "sample_pair", read)
    monkeypatch.setattr(history, "verify_saved", lambda *args: saved.append(args))
    with pytest.raises(ValueError, match="live fan totals"):
        await history.confirm(native, {}, proof)
    assert not saved
    answer = await history.confirm(native, {}, proof, installed=(intent, {3: b"fixture"}, at))
    assert saved == [({3: b"fixture"}, intent["identity"], proof)]
    assert answer["matched"] is False and answer["saved_matches_review"] is True
    assert answer["subsequent_cycles"]["cycles"] == 1
    assert answer["subsequent_cycles"]["delta"]["fan_status"] == {"seconds": 41, "changes": 2}
    assert proof["measurement"]["samples"][0]["fan_status"]["seconds"] == 500
    receipt["pending"] = False
    with pytest.raises(ValueError, match="pending"):
        await history.confirm(native, {}, proof, installed=(intent, {}, at))


@pytest.mark.parametrize(
    "case",
    [
        "reset",
        "missing edge",
        "single",
        "elapsed",
        "asymmetric",
        "unstable",
        "wrong target",
        "wrong ack",
        "no ack",
        "bad timing",
        "stale receipt",
        "wrong program",
        "other operation",
        "other counter",
        "unbound",
        "bool",
    ],
)
def test_refuse_ambiguous_post_install_runtime(case):
    receipt, proof, samples, at = scenario()
    for row in samples:
        if case == "reset":
            row["fan_command"]["seconds"] = 120
        if case == "missing edge":
            row["fan_status"]["changes"] = 12
        if case == "single":
            for item in row.values():
                item["changes"] = 13
        if case == "elapsed":
            for item in row.values():
                item["seconds"] = 610
        if case == "asymmetric":
            row["fan_status"]["seconds"] = 510
        if case == "other counter":
            row["occupancy"] = {"changes": 14, "seconds": 540}
        if case == "bool":
            row["fan_status"]["seconds"] = True
    if case == "unstable":
        samples[0]["fan_status"]["seconds"] += 1
    if case == "wrong target":
        receipt["events"][2]["detail"]["target"] = {}
    if case == "wrong ack":
        receipt["events"][3]["detail"]["invoke_id"] += 1
    if case == "no ack":
        receipt["events"].pop()
    if case == "bad timing":
        at = receipt["result"]["observed_at"]
    if case == "stale receipt":
        receipt["events"][1]["receipt_id"] = "other"
    if case == "wrong program":
        receipt["result"]["native_sha256"] = "d" * 64
    if case == "other operation":
        receipt["intent"]["change_kind"] = "application-restore"
    if case == "unbound":
        receipt["intent"]["fan_history_confirmed"] = False
    with pytest.raises(ValueError):
        history.subsequent_cycles(receipt, proof, samples, at)


async def test_after_checkpoint_natural_fan_operation_is_retained(native_link, monkeypatch):
    """Exercise transfer, interrupted verification and recovery on an authored peer."""
    from bms_tool import native_elapsed_checkpoint as timer

    from . import test_native_parallel_occupancy_history as occupancy
    from .test_native_elapsed_checkpoint import confirm
    from .test_native_measured_elapsed import missing_seconds
    from .test_native_parallel_cycle_copy import advance

    peer, _, _, native, target = native_link
    original = occupancy.with_occupancy

    def with_timer(files):
        data = original(files)
        data[12] = data[12][:-10] + occupancy.slot(8) + occupancy.slot(311)
        return data

    selected = occupancy.group.selected

    async def fan_only(*args, **kwargs):
        kwargs["include_occupancy"] = False
        return await selected(*args, **kwargs)

    monkeypatch.setattr(occupancy, "with_occupancy", with_timer)
    monkeypatch.setattr(occupancy.group, "selected", fan_only)
    _, plan, app, values = await occupancy.exercise(native_link, monkeypatch, combined=True)
    source = dict(peer.files)
    sent = missing_seconds(peer, True)
    first = await occupancy.group.install(native, plan, True)
    assert first["pending"] and first["result"]["counter_readback"]["live_seconds"] == 311
    intent = first["intent"]
    rid = intent["id"]
    check = await native.reconcile(receipt_id=rid, operation_id="read-original-zero-again")
    assert check["pending"] and check["latest_readback"]["counter_readback"]["saved_seconds"] == 0
    assert peer.files[3] == app
    review = await timer.review(
        native,
        timer.InstalledReview(
            **target,
            operation_id="review-idle-timer",
            receipt_id=rid,
            expected_firmware=intent["identity"]["firmware-revision"],
        ),
    )
    advance(values, count=2, seconds=3)
    restored = await timer.apply(native, confirm(review), installed=True)
    assert not restored["pending"], restored["latest_readback"].get("error")
    result = restored["latest_readback"]
    assert result["status"] == "verified"
    assert result["fan_history_readback"]["matched"] is False
    assert result["fan_history_readback"]["subsequent_cycles"]["cycles"] == 1
    assert sent == [("binary-value,974", 33, None, None, 311)]
    assert native.storage.load(intent["backup_id"])[1] == source
    assert peer.files[3] == app
