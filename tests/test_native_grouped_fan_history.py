"""Verify the complete grouped-drawing branch with a loopback controller."""

from copy import deepcopy

import pytest
from bms_tool import native_inline_grouped as grouped
from bms_tool import native_parallel_totals as totals
from bms_tool.moi_identity import sha

from . import test_native_inline_grouped as tools
from . import test_native_parallel_history as paired
from . import test_native_parallel_totals as counters
from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_parallel_cycle_copy import advance


async def selected(
    link, monkeypatch, *, include_occupancy=False, combined=False, unchanged=False, interlock=None
):
    target = link[-1]
    original = counters.prepare
    monkeypatch.setattr(counters, "prepare", lambda peer: original(peer, allocated_count=1300))
    peer, native, _, values, _ = await counters.target_with_counter(link)
    paired.emulate_persistence(peer, True)
    tools.collect_before_restore(native, monkeypatch)

    async def sample(mode):
        return await tools.trial(
            native,
            peer,
            target,
            mode,
            monkeypatch,
            parallel_fan=True,
            method="controller-time",
            centered=True,
        )

    trials = (
        {"combined_observation": True}
        if combined
        else {"clock_receipt": await sample("clock-30"), "flow_receipt": await sample("airflow-30")}
    )
    source = await tools.capture(native, target, "selected-drawing")
    options = dict(
        **target,
        **source,
        sampling="alternating-pulses",
        parallel_fan=True,
        first_instance=tools.FIRST,
        **(interlock or {}),
    )
    image, local = grouped.draft.from_captures(
        native,
        grouped.draft.RetainedDraft(
            **options,
            operation_id="select-grouped-observation",
            prototype_source="built-in",
            purpose="observe",
            layout="ordered-activities",
            include_identifier_counts=True,
        ),
    )
    advance(values)
    evidence = await totals.review(
        native,
        totals.FanTotalsReview(
            **target,
            **source,
            operation_id="read-grouped-fan-history",
            command_only=options.get("heat_proof") == "fan-command",
            include_occupancy=include_occupancy,
        ),
    )
    req = grouped.GroupedReview(
        **options,
        operation_id="review-grouped-with-history",
        include_occupancy=include_occupancy,
        paired_allocation_reads=True,
        **trials,
        draft_review_sha256=local["review_sha256"],
        fan_history_binding_sha256=evidence[
            "unchanged_binding_sha256" if unchanged else "copy_binding_sha256"
        ],
    )
    expected = image if unchanged else paired.copies.carry(image, evidence["points"])
    peer.decode_image(expected)
    peer.expected_fan_identifiers = set(local["compilation"]["added_objects"])
    plan = await grouped.review(native, req)
    assert plan["compilation"]["controls_outputs"] is False
    assert plan["compilation"]["candidate_sha256"] == sha(expected) == plan["payload_sha256"]
    return req, plan, expected, values


async def install(service, plan, confirm):
    request = grouped.GroupedApply(
        operation_id="install-observation-with-history",
        token=plan["token"],
        review_sha256=plan["review_sha256"],
        application_transfer_confirmed=True,
        grouped_observation_confirmed=True,
        fan_history_confirmed=confirm,
        combined_observation_confirmed=plan["grouped_request"].get("combined_observation", False),
    )
    return await service.apply_reviewed(request, default_edit=False, inline_kind=grouped.KIND)


@pytest.mark.asyncio
async def test_preserve_counters_on_verified_grouped_observation_and_return(
    native_link, monkeypatch
):
    peer, _, _, native, _ = native_link
    req, plan, expected, _ = await selected(native_link, monkeypatch)
    original = dict(peer.files)
    count = peer.events.count(("state", "start-restore"))
    actual = await install(native, plan, True)
    assert actual["result"]["status"] == "verified", actual["result"]
    assert actual["result"]["fan_history_readback"]["matched"]
    assert grouped.reconstruct(native, actual["intent"]) == expected == peer.files[3]
    altered = deepcopy(actual["intent"])
    altered["fan_history_preflight"]["matched"] = False
    with pytest.raises(ValueError, match="confirmation"):
        grouped.reconstruct(native, altered)
    recovery = paired.copies.carry(
        tools.restore.merged(original)[0],
        plan["compilation"]["fan_history"]["measurement"]["points"],
    )
    peer.decode_image(recovery)
    candidate = await paired.return_plan(native, req, actual)
    assert candidate["payload_sha256"] == sha(recovery)
    returned = await paired.apply_return(native, candidate)
    assert returned["result"]["status"] == "verified", returned["result"]
    assert returned["result"]["fan_history_readback"]["matched"]
    assert tools.restore.reconstruct_intent(native.storage, returned["intent"]) == recovery
    assert peer.files[3] == recovery
    assert native.storage.load(req.capture_id)[1] == original
    assert peer.events.count(("state", "start-restore")) == count + 2


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["confirmation", "cycle"])
async def test_no_grouped_transfer_without_fresh_measured_history(native_link, monkeypatch, phase):
    peer, _, _, native, _ = native_link
    _, plan, _, values = await selected(native_link, monkeypatch)
    before = dict(peer.files)
    starts = peer.events.count(("state", "start-restore"))
    if phase == "confirmation":
        with pytest.raises(ValueError, match="Confirm the exact fan history"):
            await install(native, plan, False)
    else:
        advance(values)
        receipt = await install(native, plan, True)
        assert receipt["result"]["status"] == "not_sent" and not receipt["pending"]
        assert receipt["intent"] is None
        assert "live fan totals" in str(receipt["result"]["errors"])
    assert peer.files == before and peer.events.count(("state", "start-restore")) == starts


@pytest.mark.parametrize("model", ["MS-VMA1630-0", "FX-PCV1630-0"])
@pytest.mark.parametrize("release", ["6.2.0.1054", "6.2.2.6"])
def test_grouped_copy_reopens_preserving_connections_and_raw_parameters(model, release):
    from bms_tool import native_parallel_history as history
    from bms_tool.moi_identity import MoiIdentity

    from .test_native_parallel_grouped import inputs

    identity, _, options, trials = inputs(model, release)
    original = counters.files(model=model)
    before = dict(original)
    app = tools.restore.merged(original)[1]
    identity["object-name"] = app.summary()["name"]
    trials["original_shape"] = tools.proof.application_shape(app)
    output, graph = grouped.compile_grouped(identity, original, options, trials)
    points, saved, digest = totals.retained(original, identity)
    capture = {"id": "a" * 32, "target": {}, "identity": identity, "evidence_sha256": "d" * 64}
    values = {
        key: {"changes": row["changes"] + 2, "seconds": row["seconds"] + 217}
        for key, row in saved.items()
    }
    samples = [values, deepcopy(values)]
    rows, status = totals.compare(points, saved, samples)
    sample = totals.binding(capture, digest, rows, status, samples)
    image, current = history.grouped_copy(capture, original, sample, output, graph)
    assert original == before
    assert current["fan_history"]["unadjusted_sha256"] == graph["candidate_sha256"]
    assert current["candidate_sha256"] == sha(image) != sha(output)
    assert current["control_edges"] == graph["control_edges"]
    assert not current["controls_outputs"] and current["old_wires_replaced"] == 0
    assert current["expanded_increase"] == len(MoiIdentity(image).data) - len(
        MoiIdentity(original[3]).data
    )
    assert current["points"] == graph["points"]
    with pytest.raises(ValueError, match="saved fan totals"):
        history.verify_saved(original, identity, current["fan_history"])
    for change in (
        {"shadow": False},
        {"controls_outputs": True},
        {"old_wires_replaced": 1},
        {"parallel_fan": False},
        {"candidate_sha256": "0" * 64},
    ):
        with pytest.raises(ValueError, match="output-free"):
            history.grouped_copy(capture, original, sample, output, {**graph, **change})
    assert original == before
