"""Synthetic snapshots of one completed cycle crossing a saved counter update."""

from types import SimpleNamespace

import pytest
from bms_tool import native_inline_grouped as grouped
from bms_tool import native_inline_grouped_valve as valve
from bms_tool import native_parallel_history as history
from bms_tool import native_parallel_totals as totals
from bms_tool import native_snapshot_restore as restore
from bms_tool.moi_identity import MoiIdentity, seal, sha

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_fan_cycle_history import stored
from .test_native_parallel_tuning_history import tuned


def example(model="MS-VMA1630-0", **changes):
    prior = tuned(model=model)
    prior[3] = restore.merged(prior)[0]
    counters = stored(
        model, change=changes.pop("change", (1, 1)), elapsed=changes.pop("elapsed", (34, 32))
    )
    current = tuned(model=model, **{"band": 3.75, "seconds": 240, **changes})
    assert current[11].startswith(counters[11])
    current[12] = counters[12] + current[12][len(counters[12]) :]
    current[3] = prior[3]
    app = MoiIdentity(prior[3])
    identity = {
        "device": f"device,{app.instance}",
        "object-name": app.summary()["name"],
        "model-name": model,
        "firmware-revision": "6.2.0.1054",
    }
    source = {
        "identity": identity,
        "target": {"address": "test"},
        "native_payload_sha256": sha(app.data),
        "operation_profile": grouped.PROFILE,
        "change_kind": grouped.KIND,
        "id": "trial",
        "evidence_sha256": "a" * 64,
    }
    result = {
        "status": "verified",
        "preservation": {
            "controls_outputs": False,
            "existing_control_connections_preserved": True,
            "native_graph_verified": True,
        },
        "system_status": 0,
        "operational": True,
        "verification_capture_id": "start",
        "receipt_id": "trial",
        "intent_sha256": "a" * 64,
        "native_sha256": sha(app.data),
    }
    capture = {
        "id": "start",
        "source_identity_matches": True,
        "target": source["target"],
        "identity": identity,
        "evidence_sha256": "b" * 64,
    }
    storage = SimpleNamespace(
        receipt=lambda _: {"intent": source, "result": result, "pending": False},
        load=lambda _: (capture, prior),
    )
    return storage, source, current


def compare(storage, source, files, delta=1):
    cap = {**storage.load("start")[0], "id": "latest", "evidence_sha256": "c" * 64}
    points, saved, digest = totals.retained(files, source["identity"])
    samples = [
        {
            k: {"changes": v["changes"] + delta, "seconds": v["seconds"] + 18}
            for k, v in saved.items()
        }
        for _ in range(2)
    ]
    return cap, totals.compare_capture(cap, files, points, saved, digest, samples)


@pytest.mark.parametrize("model", ["MS-VMA1630-0", "FX-PCV1630-0"])
def test_reopen_tuning_and_preserve_complete_cycle_in_both_copies(model):
    store, source, files = example(model)
    original = files.copy()
    report = valve._retained_tuning(store, source, files)
    assert [p["current"] for p in report["updated_prac_parameters"]] == [3.75, 240.0]
    cap, proof = compare(store, source, files)
    assert proof["status"] == "live_ahead"
    assert proof["saved_during_fan_cycle"]["initial"]["fan_command"] == {
        "changes": 100,
        "seconds": 1000,
    }
    assert history.checked_history(cap, files, proof["samples"], seal(proof)) == proof
    image, evidence = history.build(cap, files, proof, restore.merged(files)[0])
    assert evidence["recovery_sha256"] == sha(image)
    app = MoiIdentity(image)
    for cid, i in ((239, 813), (242, 812)):
        assert app.reader.scalar(restore.records(app)[cid << 22 | i], 15) == 102
    assert app.reader.scalar(restore.records(app)[252 << 22 | 909], 3414) == 3.75
    assert files == original
    with pytest.raises(ValueError, match="changed"):
        restore.fresh_current(store.load("start")[1], files)


@pytest.mark.parametrize(
    "options",
    [{"change": (0, 0)}, {"change": (1, 2)}, {"elapsed": (0, 150)}, {"elapsed": (30, -1)}],
)
def test_single_edge_is_insufficient_without_the_same_first_edge(options):
    store, source, files = example(**options)
    cap, result = compare(store, source, files)
    assert result["status"] == "diverged"
    with pytest.raises(ValueError):
        history.checked_history(cap, files, result["samples"], seal(result))


@pytest.mark.parametrize(
    "change", [{"period": 46}, {"seconds": -2}, {"band": 0}, {"change": (-1, 2)}]
)
def test_reject_other_changes_and_counter_resets(change):
    store, source, files = example(**change)
    with pytest.raises(ValueError):
        valve._retained_tuning(store, source, files)


def test_reject_wrong_verified_installation_and_stale_binding():
    store, source, files = example()
    cap, measurement = compare(store, source, files)
    measurement["samples"][0]["fan_status"]["seconds"] += 1
    with pytest.raises(ValueError):
        history.checked_history(cap, files, measurement["samples"], seal(measurement))
    store.receipt("trial")["result"]["verification_capture_id"] = "missing"
    with pytest.raises(ValueError):
        valve._retained_tuning(store, source, files)


async def test_retain_pid_and_fan_totals_after_valve_restart(native_link, monkeypatch):
    """Exercise a measured native valve review, restart and re-open on a UDP peer."""
    import struct

    from bms_tool.mstp import header_crc

    from . import test_native_grouped_fan_history as fan
    from . import test_native_parallel_history as paired
    from .test_native_inline_grouped import FIRST, capture, joined
    from .test_native_inline_grouped_readback import check_receipt
    from .test_native_parallel_cycle_copy import advance

    peer, _, _, service, target = native_link
    original = fan.counters.files

    def encode(raw):
        return raw + bytes([header_crc(raw) ^ 255])

    def fixture(omit, model):
        assert omit is None
        data = original(omit, model)
        extra = tuned(model=model, source=joined)
        # The peer rebuilds the final four Unsigned slots on restart.
        directory = bytearray(extra[11][-48:] + data[11][-64:])
        offset = len(data[12]) - 20
        for j in range(7):
            struct.pack_into(">H", directory, 16 * j + 12, offset + 5 * j)
        data[3] = extra[3]
        data[11] = data[11][:-64] + bytes(directory)
        data[12] = data[12][:-20] + extra[12][-15:] + data[12][-20:]
        return data

    monkeypatch.setattr(fan.counters, "files", fixture)
    source, initial, _, values = await fan.selected(native_link, monkeypatch, combined=True)
    receipt = await fan.install(service, initial, True)
    assert receipt["result"]["status"] == "verified"
    graph = receipt["intent"]["compilation"]
    peer.grouped_settings = {v["object"]: k for k, v in graph["new_avs"].items()}
    base, draft = valve.draft.from_captures(
        service,
        valve.draft.RetainedDraft(
            **target,
            capture_id=source.capture_id,
            snapshot_sha256=source.snapshot_sha256,
            operation_id="paired-control-copy",
            parallel_fan=True,
            first_instance=FIRST,
            prototype_source="built-in",
            layout="ordered-activities",
            sampling="alternating-pulses",
            purpose="control",
            include_identifier_counts=True,
        ),
    )
    advance(values, count=1, seconds=35)
    mid = b"".join(encode(values[k, p][0].to_bytes(4, "big")) for k in (4, 3) for p in (15, 33))
    peer.files[12] = (
        peer.files[12][:-35] + encode(struct.pack(">f", 3.75)) + peer.files[12][-30:-20] + mid
    )
    advance(values, count=1, seconds=13)
    prior = dict(peer.files)
    now = await capture(service, target, "intermediate-application")
    results = []

    async def activate(trace, tick):
        peer.budget[1292] = len(MoiIdentity(prior[3]).records) + 31
        data = await totals.review(
            service,
            totals.FanTotalsReview(**target, **now, operation_id="retain-intermediate-counter"),
        )
        assert "saved_during_fan_cycle" in data
        opts = valve.ValveReview(
            **target,
            **now,
            operation_id="review-retained-tuning",
            routed_valve_reads=True,
            observation_receipt_id=receipt["intent"]["id"],
            observation_sha256=trace["evidence_sha256"],
            control_draft_sha256=draft["review_sha256"],
            parallel_fan=True,
            fan_history_binding_sha256=data["copy_binding_sha256"],
        )
        expected = paired.copies.carry(restore.merged({**prior, 3: base})[0], data["points"])
        plan = await valve.review(service, opts)
        assert plan["compilation"]["retained_tuning"]["updated_prac_parameters"] == [
            {"object": "252,909", "property": 3414, "returned": 5.0, "current": 3.75}
        ]
        assert sha(expected) == plan["payload_sha256"]
        peer.decode_image(expected)
        apply = valve.ValveApply(
            operation_id="carry-current-tuning",
            token=plan["token"],
            review_sha256=plan["review_sha256"],
            valve_connection_confirmed=True,
            application_transfer_confirmed=True,
            fan_history_confirmed=True,
        )
        result = await service.apply_reviewed(apply, default_edit=False, inline_kind=valve.KIND)
        assert result["result"]["status"] == "verified", result["result"]
        assert result["result"]["fan_history_readback"]["matched"]
        assert not result["pending"]
        assert valve.reconstruct(service, result["intent"]) == peer.files[3] == expected
        assert service.storage.load(now["capture_id"])[1] == prior
        assert restore.merged(peer.files)[1].data == MoiIdentity(expected).data
        tick.connected_valve = True
        results.append(result)

    await check_receipt(
        peer,
        service,
        target,
        monkeypatch,
        receipt,
        method="controller-time",
        centered=True,
        routed=True,
        after_proof=activate,
    )
    assert len(results) == 1
