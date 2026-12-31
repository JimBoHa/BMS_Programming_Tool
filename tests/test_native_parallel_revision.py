"""An authored legacy program must be recognized exactly before proof migration."""

import pytest
from bms_tool import native_parallel_revision as revision
from bms_tool.moi_identity import MoiIdentity
from bms_tool.native_heat_proof import pair
from bms_tool.native_parallel_sequence import compile_parallel

from .test_native_inline_grouped import FIRST, joined
from .test_native_parallel_reheat import sample


@pytest.mark.parametrize("connected", [True, False])
def test_parallel_replacement_matches_clean_build(connected):
    source = sample("MS-VMA1630-0", source=joined)
    old, _ = compile_parallel(
        source, FIRST, purpose="control" if connected else "observe", low_gain=True
    )
    current = {**source, 3: old}
    output, graph = revision.drawings(source, current, FIRST, connected)
    _, expected, report = pair(source, FIRST, mode="fan-status", zone=False, low_gain=True)
    assert MoiIdentity(output).data == MoiIdentity(expected).data
    assert graph["selectors"] == report["observation_readback"]["signals"]["control"]
    assert "fan_contact" in graph["selectors"]
    assert "fan_command" not in graph["selectors"]
    assert graph["prior_parallel"]["connected"] is connected
    assert len(graph["added_objects"]) < len(graph["prior_parallel"]["removed"])
    with pytest.raises(ValueError, match="exact prior"):
        revision.drawings(source, current, FIRST, not connected)
    with pytest.raises(ValueError, match="exact prior"):
        revision.drawings(source, {**current, 3: output}, FIRST, True)


def test_replay_requires_exact_route_legacy_capture_and_six_totals():
    from types import SimpleNamespace

    from bms_tool import native_inline_grouped_valve as valve
    from bms_tool import native_parallel_totals as totals
    from bms_tool.moi_identity import seal, sha

    from .test_native_parallel_occupancy_history import original

    source, prior, _, _ = original(release="6.2.0.1054")
    route = dict(router="192.0.2.1", dnet=42, address="42:3")
    prior.update(target=route, source_identity_matches=True)
    identity = prior["identity"]
    image, _ = compile_parallel(source, FIRST, purpose="control", low_gain=True)
    current = {**source, 3: image}
    live = {**prior, "id": "b" * 32, "evidence_sha256": "e" * 64}
    captures = {prior["id"]: (prior, source), live["id"]: (live, current)}
    service = SimpleNamespace(
        storage=SimpleNamespace(load=captures.__getitem__),
        target=lambda o: o.model_dump(include=set(route)),
    )
    points, saved, digest = totals.retained(current, identity, include_occupancy=True)
    samples = [saved, saved.copy()]
    binding = seal(totals.compare_capture(live, current, points, saved, digest, samples))
    _, desired, _ = pair(source, FIRST, mode="fan-status", zone=False, low_gain=True)
    opts = valve.ValveReview(
        **route,
        device=identity["device"],
        operation_id="prior-proof-review",
        capture_id=live["id"],
        snapshot_sha256=live["evidence_sha256"],
        observation_sha256=sha(MoiIdentity(image).data),
        control_draft_sha256=sha(desired),
        prior_parallel=revision.PriorParallel(
            capture_id=prior["id"],
            snapshot_sha256=prior["evidence_sha256"],
            first_instance=FIRST,
            connected=True,
            last_restore_time="2025-01-01 00:00",
        ),
        fan_history_binding_sha256=binding,
        parallel_fan=True,
        low_gain=True,
        routed_valve_reads=True,
        slow_routed_transfer=True,
        verify_missing_block=True,
        deliver_absent_block=True,
        check_prefix_progress=True,
        verify_first_block=True,
    )
    raw, graph = valve.compile_valve(service, opts, identity, current)
    out, config = valve.measured.bind(live, current, opts, raw, graph, samples)
    body = dict(
        **valve.receipt_fields(opts),
        identity=identity,
        target=route,
        compilation=config,
        payload_sha256=sha(out),
        snapshot_sha256=opts.snapshot_sha256,
    )
    assert valve.fresh_compile(service, body, current) == (out, config)
    intent = dict(
        **body,
        change_kind=valve.KIND,
        operation_profile=valve.PROFILE,
        backup_id=live["id"],
        review_capture_id=live["id"],
        native_payload_sha256=sha(MoiIdentity(out).data),
        valve_connection_confirmed=True,
        application_transfer_confirmed=True,
        block_readback_confirmed=True,
        absent_block_confirmed=True,
        prefix_progress_confirmed=True,
        first_block_confirmed=True,
        slow_routed_confirmed=True,
        fan_history_confirmed=True,
        fan_history_preflight={"matched": True, "samples": samples, "missed_reads": []},
    )
    assert valve.reconstruct(service, intent) == out
    with pytest.raises(ValueError, match="prior|original"):
        valve.compile_valve(service, opts, dict(identity, device="device,9"), current)
    with pytest.raises(ValueError, match="history"):
        valve.reconstruct(service, dict(intent, fan_history_confirmed=False))
    prior["target"] = {**route, "address": "42:7"}
    with pytest.raises(ValueError, match="route"):
        valve.reconstruct(service, intent)
