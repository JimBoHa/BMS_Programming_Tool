"""Activate one valve connection while preserving a measured fan drawing, then verify return."""

from copy import deepcopy

import pytest
from bms_tool import native_inline_grouped_valve as valve
from bms_tool import native_parallel_totals as totals
from bms_tool.moi_identity import MoiIdentity, sha

from . import test_native_grouped_fan_history as grouped
from . import test_native_parallel_history as paired
from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_grouped import FIRST, capture
from .test_native_inline_grouped_readback import check_receipt
from .test_native_parallel_cycle_copy import advance


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "again, with_occupancy", [(False, False), (True, False), (False, True), (True, True)]
)
async def test_confirmed_valve_keeps_fan_measurements_and_returns(
    native_link, monkeypatch, again, with_occupancy
):
    peer, _, _, service, target = native_link
    if with_occupancy:
        from .test_native_parallel_occupancy_history import exercise

        source, initial, _, values = await exercise(native_link, monkeypatch)
    else:
        source, initial, _, values = await grouped.selected(native_link, monkeypatch)
    before = dict(peer.files)
    result = await grouped.install(service, initial, True)
    assert result["result"]["status"] == "verified"
    graph = result["intent"]["compilation"]
    peer.grouped_settings = {x["object"]: name for name, x in graph["new_avs"].items()}
    request = dict(capture_id=source.capture_id, snapshot_sha256=source.snapshot_sha256)
    base, review = valve.draft.from_captures(
        service,
        valve.draft.RetainedDraft(
            **target,
            **request,
            operation_id="measured-local-control",
            parallel_fan=True,
            first_instance=FIRST,
            prototype_source="built-in",
            layout="ordered-activities",
            sampling="alternating-pulses",
            purpose="control",
            include_identifier_counts=True,
        ),
    )
    expected = paired.copies.carry(base, graph["fan_history"]["measurement"]["points"])
    prior = dict(peer.files)
    live = await capture(service, target, "observed-fan-history")
    receipts = []

    async def activate(proof, tick):
        nonlocal expected
        peer.budget[1292] = len(MoiIdentity(prior[3]).records) + 31
        opts = valve.ValveReview(
            **target,
            **live,
            operation_id="connect-with-history-review",
            observation_receipt_id=result["intent"]["id"],
            observation_sha256=proof["evidence_sha256"],
            control_draft_sha256=review["review_sha256"],
            parallel_fan=True,
        )
        if again:
            advance(values)
            with pytest.raises(ValueError, match="cycled"):
                await valve.review(service, opts)
            new = await totals.review(
                service,
                totals.FanTotalsReview(
                    **target,
                    **live,
                    operation_id="new-cycle-before-connection",
                    include_occupancy=with_occupancy,
                ),
            )
            if with_occupancy:
                unchanged = new["points"][totals.OCCUPANCY]
                assert unchanged["live"] == unchanged["saved"] == {"changes": 8, "seconds": 311}
                assert new["status"] == "live_ahead"
            opts = opts.model_copy(
                update={"fan_history_binding_sha256": new["copy_binding_sha256"]}
            )
            expected = paired.copies.carry(expected, new["points"])
        plan = await valve.review(service, opts)
        assert plan["payload_sha256"] == sha(expected)
        if with_occupancy:
            assert plan["compilation"]["occupancy_history_object"] == "binary-value,974"
            assert plan["compilation"]["fan_history"]["measurement"]["points"][totals.OCCUPANCY][
                "live"
            ] == {"changes": 8, "seconds": 311}
        assert len(plan["compilation"]["connections"]) == 1
        assert plan["compilation"]["identifier_counts"]["added"] == 0
        peer.decode_image(expected)
        apply = valve.ValveApply(
            operation_id="connect-with-history",
            token=plan["token"],
            review_sha256=plan["review_sha256"],
            valve_connection_confirmed=True,
            application_transfer_confirmed=True,
            fan_history_confirmed=True,
        )
        receipt = await service.apply_reviewed(apply, default_edit=False, inline_kind=valve.KIND)
        assert receipt["result"]["status"] == "verified", receipt["result"]
        assert receipt["result"]["fan_history_readback"]["matched"] and not receipt["pending"]
        assert valve.reconstruct(service, receipt["intent"]) == peer.files[3] == expected
        bad = deepcopy(receipt["intent"])
        bad["fan_history_confirmed"] = False
        with pytest.raises(ValueError, match="confirmation"):
            valve.reconstruct(service, bad)
        tick.connected_valve = True
        receipts.append(receipt)

    await check_receipt(peer, service, target, monkeypatch, result, after_proof=activate)
    (connected,) = receipts
    recent = await totals.review(
        service,
        totals.FanTotalsReview(
            **target,
            **request,
            operation_id="new-cycle-before-historical-return",
            include_occupancy=with_occupancy,
        ),
    )
    recovery = paired.copies.carry(grouped.tools.restore.merged(before)[0], recent["points"])
    peer.decode_image(recovery)
    proposal = await paired.return_plan(service, source, connected, recent["copy_binding_sha256"])
    assert proposal["payload_sha256"] == sha(recovery)
    back = await paired.apply_return(service, proposal)
    assert back["result"]["status"] == "verified", back["result"]
    assert peer.files[3] == recovery and service.storage.load(source.capture_id)[1] == before
    assert grouped.tools.restore.reconstruct_intent(service.storage, back["intent"]) == recovery


@pytest.mark.parametrize("model", ["MS-VMA1630-0", "FX-PCV1630-0"])
@pytest.mark.parametrize("release", ["6.2.0.1054", "6.2.2.6"])
@pytest.mark.parametrize("response", ["standard", "early-taper", "low-gain"])
def test_one_wire_with_measured_history_preserves_the_fan_drawing(model, release, response):
    from bms_tool import native_parallel_valve_history as measured

    from .test_native_parallel_grouped import inputs

    identity, _, options, trials = inputs(model, release)
    options.early_taper = response == "early-taper"
    options.low_gain = response == "low-gain"
    original = grouped.counters.files(model=model)
    source = grouped.tools.restore.merged(original)[1]
    identity["object-name"] = source.summary()["name"]
    trials["original_shape"] = grouped.tools.proof.application_shape(source)
    observed, graph = grouped.grouped.compile_grouped(identity, original, options, trials)
    control, report = valve.draft.reviewed_draft(original, options, "control")
    if response != "standard":
        assert graph["discharge_response"] == report["compilation"]["discharge_response"]
        assert graph["discharge_response"]["profile"] == response + "/1"
    else:
        assert "discharge_response" not in graph
    points, saved, digest = totals.retained(original, identity)
    capture = {"id": "a" * 32, "target": {}, "identity": identity, "evidence_sha256": "d" * 64}
    values = {
        key: {"changes": row["changes"] + 2, "seconds": row["seconds"] + 217}
        for key, row in saved.items()
    }
    samples = [values, deepcopy(values)]
    rows, status = totals.compare(points, saved, samples)
    sample = totals.binding(capture, digest, rows, status, samples)
    image, current = paired.history.grouped_copy(capture, original, sample, observed, graph)
    proof = current["fan_history"]
    saved_slots = bytearray(original[12][:-20])
    for name in ("fan_command", "fan_status"):
        for field in ("changes", "seconds"):
            raw = values[name][field].to_bytes(4, "big")
            saved_slots.extend(raw + bytes([paired.header_crc(raw) ^ 255]))
    installed = {**original, 3: image, 12: bytes(saved_slots)}
    before = dict(installed)

    def connect(history):
        return valve.connect(
            installed,
            image,
            control,
            report["compilation"],
            parallel_proof=report["comparison"],
            measured_pair=(observed, history),
        )

    connected, review = connect(proof)
    assert installed == before
    assert connected == paired.copies.carry(control, rows)
    assert len(review["connections"]) == 1 and review["added_objects"] == []
    assert review["parallel_fan"] and review["controls_outputs"]
    assert not review["field_execution_verified"]
    measured.verify_counters({**installed, 3: connected}, proof)
    with pytest.raises(ValueError, match="installed fan totals"):
        measured.verify_counters({**original, 3: connected}, proof)
    for changed in ("unadjusted_sha256", "result_sha256"):
        with pytest.raises(ValueError, match="measured history"):
            connect({**proof, changed: "b" * 64})
    altered = deepcopy(proof)
    altered["measurement"]["points"]["fan_command"]["live"]["seconds"] += 1
    with pytest.raises(ValueError, match="measured history"):
        connect(altered)
