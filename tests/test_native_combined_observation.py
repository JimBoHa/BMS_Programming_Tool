"""One output-free calculation then one separately reviewed valve connection."""

from copy import deepcopy
from types import MethodType

import pytest
from bms_tool import native_combined_observation as combined
from bms_tool import native_inline_grouped as group
from bms_tool import native_inline_grouped_valve as valve
from bms_tool.moi_identity import MoiIdentity
from bms_tool.native_snapshot_restore import merged

from . import test_native_inline_grouped as tools
from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_grouped_readback import check_receipt
from .test_native_parallel_grouped import inputs
from .test_native_parallel_observation import prepare


@pytest.mark.parametrize("model", sorted(group.primitives.MODELS))
@pytest.mark.parametrize("release", sorted(group.primitives.FIRMWARE))
def test_routed_observation_matches_the_original_output_free_image(model, release):
    identity, files, options, history = inputs(model, release)
    legacy, previous = group.compile_grouped(identity, files, options, history)
    options.combined_observation = True
    options.dnet = 27
    options.clock_receipt = options.flow_receipt = None
    options.prior_observation_receipt = options.prior_return_receipt = None
    options.combine_clock_observations = False
    options.device = identity["device"]
    options.capture_id = "f" * 32
    options.snapshot_sha256 = "a" * 64
    review = combined.plan(options, identity, files)
    image, graph = group.compile_grouped(identity, files, options, review)
    assert image == legacy and graph["old_wires_replaced"] == 0
    assert graph["routed_block_pause_seconds"] == 0.25
    assert "routed_block_pause_seconds" not in previous
    assert graph == {**previous, "sampling_proof": review, "routed_block_pause_seconds": 0.25}
    with pytest.raises(ValueError, match="combined calculation plan"):
        group.compile_grouped(identity, files, options, history)
    options.router = "192.0.2.3"
    options.slow_routed_transfer = True
    slow_image, slow_graph = group.compile_grouped(identity, files, options, review)
    assert slow_image == image
    assert slow_graph == {**graph, "routed_block_pause_seconds": 1.25}


def test_spacing_requires_reviewed_route_and_explicit_confirmation():
    from types import SimpleNamespace

    request = dict(dnet=21, router="192.0.2.1", parallel_fan=True, slow_routed_transfer=True)
    for fields in ({"dnet": None}, {"router": None}, {"parallel_fan": False}):
        with pytest.raises(ValueError, match="routed"):
            group.spacing(SimpleNamespace(**{**request, **fields}), True)
    opts = SimpleNamespace(**request)
    with pytest.raises(ValueError, match="paced"):
        group.spacing(opts, False)
    for kind in ("grouped_request", "valve_request"):
        body = {kind: request, "compilation": group.spacing(opts, True)}
        group.confirm_spacing(body, True)
        with pytest.raises(ValueError, match="spacing"):
            group.confirm_spacing(body, False)
        body["compilation"]["routed_block_pause_seconds"] = 0.25
        with pytest.raises(ValueError, match="spacing"):
            group.confirm_spacing(body, True)
        with pytest.raises(ValueError, match="spacing"):
            group.confirm_spacing({"compilation": {}}, True)


@pytest.mark.parametrize("parallel", [False, True])
async def test_two_transfers_with_controller_specific_measurements(
    native_link, monkeypatch, parallel
):
    await combined_trial(native_link, monkeypatch, parallel)


@pytest.mark.parametrize(("parallel", "selection"), [(True, "fan-status"), (False, "inline-flow")])
async def test_explicit_interlock_observation_connection_and_return(
    native_link, monkeypatch, parallel, selection
):
    await combined_trial(native_link, monkeypatch, parallel, selection=selection)


async def combined_trial(
    native_link,
    monkeypatch,
    parallel,
    stage_peer=None,
    *,
    slow=False,
    deliver=False,
    progress=False,
    check_first=False,
    selection=None,
):
    peer, _, _, native, target = native_link
    if parallel:
        prepare(peer, allocated_count=1300)
    else:
        tools.observation_peer(peer, "", first_instance=tools.FIRST, allocated_count=1200)
        tools.serve_inputs(peer)
        tools.install_budget_peer(peer)
        peer.budget[863] = 210000
        peer.files = tools.joined()
        monkeypatch.setattr(peer, "do_ReadPropertyMultipleRequest", MethodType(tools.absent, peer))
    tools.collect_before_restore(native, monkeypatch)
    original = merged(peer.files)[0]
    before = await tools.capture(native, target, "combined-source")
    opts = dict(
        **target,
        **before,
        sampling="alternating-pulses",
        first_instance=tools.FIRST,
        parallel_fan=parallel,
        heat_proof=selection,
        low_gain=True,
    )

    def draft(purpose):
        return group.draft.from_captures(
            native,
            group.draft.RetainedDraft(
                **opts,
                operation_id="combined-" + purpose,
                prototype_source="built-in",
                purpose=purpose,
                layout="ordered-activities",
                include_identifier_counts=True,
            ),
        )

    image, report = draft("observe")
    if selection:
        assert report["compilation"]["heat_proof"] == selection
    peer.decode_image(image)
    if parallel:
        peer.expected_fan_identifiers = set(report["compilation"]["added_objects"])
    req = group.GroupedReview(
        **opts,
        operation_id="combined-observation",
        draft_review_sha256=report["review_sha256"],
        combined_observation=True,
        slow_routed_transfer=slow,
    )
    plan = await group.review(native, req)
    graph = plan["compilation"]
    assert graph["old_wires_replaced"] == 0 and not graph["controls_outputs"] and graph["shadow"]
    assert graph["sampling_proof"]["status"] == "awaiting-live-measurement"
    assert not {"clock_receipt", "flow_receipt"}.intersection(plan["grouped_request"])
    proposal = group.GroupedApply(
        operation_id="apply-combined-observation",
        token=plan["token"],
        review_sha256=plan["review_sha256"],
        application_transfer_confirmed=True,
        grouped_observation_confirmed=True,
        slow_routed_confirmed=slow,
    )
    with pytest.raises(ValueError, match="Confirm only the combined"):
        await native.apply_reviewed(proposal, default_edit=False, inline_kind=group.KIND)
    assert not any(e == ("state", "start-restore") for e in peer.events)
    plan = await group.review(native, req)
    apply = proposal.model_copy(
        update=dict(
            token=plan["token"],
            review_sha256=plan["review_sha256"],
            combined_observation_confirmed=True,
            operation_id="confirmed-combined-application",
        )
    )
    result = await native.apply_reviewed(apply, default_edit=False, inline_kind=group.KIND)
    assert result["result"]["status"] == "verified" and not result["pending"], result["result"]
    it = result["intent"]
    assert group.reconstruct(native, it) == peer.files[3] == image
    if slow:
        assert it["compilation"]["routed_block_pause_seconds"] == 1.25
        with pytest.raises(ValueError, match="spacing"):
            group.reconstruct(native, {**it, "slow_routed_confirmed": False})
    assert (
        it["combined_observation_confirmed"]
        and not result["result"]["preservation"]["runtime_sampling_verified"]
    )
    with pytest.raises(ValueError, match="confirmation"):
        group.reconstruct(native, {**it, "combined_observation_confirmed": False})
    tamper = deepcopy(it)
    tamper["compilation"]["sampling_proof"]["device"] = "device,32"
    with pytest.raises(ValueError, match="combined calculation plan"):
        group.reconstruct(native, tamper)
    peer.grouped_settings = {v["object"]: k for k, v in graph["new_avs"].items()}
    control, review = draft("control")

    async def connect(proof, tick):
        combined.require_measurements(proof)
        assert peer.files[3] == image and peer.events.count(("state", "start-restore")) == 1
        peer.budget[1292] = len(MoiIdentity(image).records) + 31
        live = await tools.capture(native, target, "current-calculation")
        option = valve.ValveReview(
            **target,
            **live,
            observation_receipt_id=it["id"],
            operation_id="separate-control-review",
            parallel_fan=parallel,
            low_gain=True,
            routed_valve_reads=True,
            verify_missing_block=stage_peer is not None,
            deliver_absent_block=deliver,
            check_prefix_progress=progress,
            verify_first_block=check_first,
            slow_routed_transfer=slow,
            control_draft_sha256=review["review_sha256"],
            observation_sha256=proof["evidence_sha256"],
        )
        with pytest.raises(ValueError, match="latest matching"):
            await valve.review(native, option.model_copy(update={"observation_sha256": "0" * 64}))
        accepted = await valve.review(native, option)
        # The original inline sequence connects the valve and its companion
        # signal. A parallel sequence changes only the final valve input.
        expected_changes = (1, 0) if parallel else (2, 1)
        assert (
            len(accepted["compilation"]["connections"]),
            len(accepted["compilation"]["added_objects"]),
        ) == expected_changes
        peer.decode_image(control)
        live_req = valve.ValveApply(
            operation_id="separate-valve-apply",
            token=accepted["token"],
            review_sha256=accepted["review_sha256"],
            valve_connection_confirmed=True,
            application_transfer_confirmed=True,
            slow_routed_confirmed=slow,
        )
        if stage_peer:
            native.files.block_reply_timeout = 0.4
            with pytest.raises(ValueError, match="block readback policy"):
                await native.apply_reviewed(live_req, default_edit=False, inline_kind=valve.KIND)
            accepted = await valve.review(native, option)
            live_req = live_req.model_copy(
                update={
                    "token": accepted["token"],
                    "review_sha256": accepted["review_sha256"],
                    "block_readback_confirmed": True,
                    "absent_block_confirmed": deliver,
                    "prefix_progress_confirmed": progress,
                    "first_block_confirmed": check_first,
                }
            )
            lost = stage_peer(peer, monkeypatch)
        end = await native.apply_reviewed(live_req, default_edit=False, inline_kind=valve.KIND)
        if slow:
            assert end["intent"]["compilation"]["routed_block_pause_seconds"] == 1.25
            with pytest.raises(ValueError, match="spacing"):
                valve.reconstruct(native, {**end["intent"], "slow_routed_confirmed": False})
        if stage_peer:
            assert end["result"]["status"] == "verified", end["result"]
            assert not end["result"]["all_block_acks_received"]
            assert [end["result"]["block_readback"]["invoke_id"]] == lost
            assert end["intent"]["block_readback_confirmed"]
            if deliver:
                assert end["intent"]["absent_block_confirmed"]
                if progress:
                    assert end["intent"]["prefix_progress_confirmed"]
                    version = 4 if check_first else 3
                    assert (
                        end["result"]["block_readback"]["profile"]
                        == f"routed-valve-prefix/{version}"
                    )
                    with pytest.raises(ValueError, match="block readback policy"):
                        valve.reconstruct(
                            native, {**end["intent"], "prefix_progress_confirmed": False}
                        )
                if check_first:
                    assert end["intent"]["first_block_confirmed"]
                    with pytest.raises(ValueError, match="block readback policy"):
                        valve.reconstruct(native, {**end["intent"], "first_block_confirmed": False})
                    first_proof = end["result"]["block_readback"]
                    assert first_proof["offset"] == 0 and not first_proof["absent"]
                    blocks = [
                        e["detail"]
                        for e in end["events"]
                        if e["stage"] == "dispatch-application-block"
                    ]
                    assert [block["offset"] for block in blocks] == list(
                        range(0, len(control), 384)
                    )
                    assert blocks[1]["previous_block_readback"] == first_proof
                else:
                    assert end["result"]["block_readback"]["absent"]
                    affected = [
                        e["detail"]
                        for e in end["events"]
                        if e["stage"] == "dispatch-application-block"
                        and e["detail"]["offset"] == 384
                    ]
                    assert (
                        len(affected) == 2 and affected[0]["invoke_id"] != affected[1]["invoke_id"]
                    )
                    assert affected[1]["absent_block_readback"] == end["result"]["block_readback"]
                with pytest.raises(ValueError, match="block readback policy"):
                    valve.reconstruct(native, {**end["intent"], "absent_block_confirmed": False})
            with pytest.raises(ValueError, match="block readback policy"):
                valve.reconstruct(native, {**end["intent"], "block_readback_confirmed": False})
        assert end["result"]["status"] == "verified" and not end["pending"], end["result"]
        assert peer.files[3] == control == valve.reconstruct(native, end["intent"])
        if selection:
            assert end["intent"]["compilation"]["heat_proof"] == selection

    await check_receipt(
        peer,
        native,
        target,
        monkeypatch,
        result,
        method="controller-time",
        centered=True,
        routed=True,
        after_proof=connect,
    )
    assert peer.events.count(("state", "start-restore")) == 2
    peer.decode_image(original)
    await tools.original(native, peer, target, "combined-return", before, original)


@pytest.mark.parametrize(
    "invalid",
    [
        {"clock_receipt": "a" * 32},
        {"flow_receipt": "b" * 32},
        {"prior_return_receipt": "d" * 32},
        {"prior_observation_receipt": "c" * 32},
        {"sampling": "guarded-second"},
        {"combine_clock_observations": True},
        {"combined_observation": False},
    ],
)
async def test_no_mixed_or_missing_proof(native_link, invalid):
    peer, _, _, _, target = native_link
    initial = list(peer.events)
    request = dict(
        **target,
        operation_id="separate-proof-methods",
        capture_id="3" * 32,
        snapshot_sha256="e" * 64,
        first_instance=tools.FIRST,
        sampling="alternating-pulses",
        draft_review_sha256="f" * 64,
        combined_observation=True,
    )
    selected = group.GroupedReview(**request)
    with pytest.raises(ValueError, match="combined observation"):
        group.GroupedReview(**{**request, **invalid})
    with pytest.raises(ValueError):
        combined.plan(selected, {"device": "device,345"}, {})
    legacy = group.GroupedReview(
        **{
            **request,
            "combined_observation": False,
            "clock_receipt": "a" * 32,
            "flow_receipt": "b" * 32,
        }
    )
    assert "combined_observation" not in group.receipt_fields(legacy)["grouped_request"]
    assert peer.events == initial


@pytest.mark.parametrize(
    "field,value",
    [
        ("countdown_advance", 59),
        ("register_positions", 29),
        ("max_countdown_difference_hundredths", 501),
        ("errors", {"false_flow_above_lockout": 1}),
        ("time_source", "host"),
        ("observed_seconds", 29),
        ("airflow_indication", {"comparisons": 30, "agreement": 0.89}),
    ],
)
def test_live_evidence_bounds(field, value):
    window = dict(
        status="matched",
        mode="airflow-30",
        time_source=combined.INDICATION,
        register_positions=30,
        observed_seconds=30,
        countdown_advance=60,
        max_countdown_difference_hundredths=500,
        errors={},
        airflow_indication=dict(comparisons=30, agreement=0.9),
    )
    trace = dict(
        timer_durations={"plan": True},
        clock_alignment={"checked": True},
        controller_time=dict(profile=combined.INDICATION, register_layout="centered"),
        comparison=dict(
            status="matched", window=window, proposed_output=dict(status="matched", stable_reads=30)
        ),
    )
    combined.require_measurements(trace)
    for key in ("timer_durations", "clock_alignment", "controller_time"):
        with pytest.raises(ValueError, match="combined timer"):
            combined.require_measurements({**trace, key: None})
    window[field] = value
    with pytest.raises(ValueError, match="combined timer"):
        combined.require_measurements(trace)
