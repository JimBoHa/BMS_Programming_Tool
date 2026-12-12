"""A complete thirty-second window with typed three-input sums on two legacy releases."""

from collections import deque
from types import SimpleNamespace

import pytest
from bms_tool.moi_identity import MoiIdentity, seal
from bms_tool.moi_parameters import ParameterApplication
from bms_tool.native_inline_monitor import compile_monitor
from bms_tool.native_inline_monitor_transfer import (
    ClockMonitorReview,
    MonitorApply,
    review,
    validate_review,
)
from bms_tool.native_inline_window import check_capacity, compact_diagnostic

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_handoff import OPTIONS, peer_sources
from .test_native_inline_register import station
from .test_native_window_observation import Diagram, collect_before_restore, install_budget_peer


@pytest.mark.parametrize("model", ["MS-VMA1630-0", "FX-PCV1630-0"])
@pytest.mark.parametrize("mode", ["clock-30", "airflow-30"])
def test_compact_window_sums_every_second_across_rollovers(model, mode):
    files = station(model, wide=True)
    normal, full = compile_monitor(files, 2020, window_probe=mode)
    binary, report = compile_monitor(files, 2020, window_probe=mode, compact_window=True)
    assert compact_diagnostic(report) and not compact_diagnostic(full)
    assert full["new_records"] - report["new_records"] == 42
    assert full["new_blocks"] - report["new_blocks"] == 14
    assert report["observations"] == full["observations"]
    probe = report["window_probe"]
    assert len(set(probe["samples"])) == 30
    diagrams = [Diagram(payload, d) for payload, d in [(binary, report), (normal, full)]]
    assert sum(k == 7002 for i, k in diagrams[0].inputs) == 14
    expected = deque(maxlen=30)
    for n in range(96):
        phase = (64 - n) % 60
        for flow in (11 * n % 823, 3 * n % 157):
            actual, prior = [
                diagram.scan(phase, flow, witness_already_current=True) for diagram in diagrams
            ]
            assert actual[probe["mean"]] == pytest.approx(prior[full["window_probe"]["mean"]])
            if len(expected) == 30:
                assert actual[probe["mean"]] == pytest.approx(sum(expected) / 30)
        expected.append(phase if mode == "clock-30" else flow)


def test_three_input_layout_is_required_and_historical_modes_remain_separate():
    with pytest.raises(ValueError, match="typed three-input"):
        compile_monitor(station(), 2020, window_probe="clock-30", compact_window=True)
    files = station(wide=True)
    for mode, version in (("off", 2), ("airflow-edge", 2), ("clock-30", 1)):
        with pytest.raises(ValueError, match="three-input"):
            compile_monitor(
                files, 2020, compact_window=True, window_probe=mode, window_revision=version
            )


async def test_compact_budget_does_not_expand_limits_or_permit_an_incomplete_profile():
    _, report = compile_monitor(
        station(wide=True), 2020, window_probe="clock-30", compact_window=True
    )

    async def atom(session, oid, pid, kind):
        return {1291: 3000, 1292: 1200, 863: 150000}[pid]

    device = {"device": "device,200", "firmware-revision": "6.2.2.6"}
    node = SimpleNamespace(input_atomic=atom)
    probe = report["window_probe"]
    for key, value in (
        ("revision", 1),
        ("samples", ["x"] * 30),
        ("controls_outputs", True),
        ("sum_inputs", 2),
    ):
        with pytest.raises(ValueError, match="profile"):
            await check_capacity(
                node, None, device, {**report, "window_probe": {**probe, key: value}}
            )
    with pytest.raises(ValueError, match="profile"):
        await check_capacity(node, None, device, {**report, "floating_valve": {}})
    for key, value in (("records", 1801), ("root_members", 201), ("root_bytes", 5501)):
        high = {**probe, "resources": {**probe["resources"], key: value}}
        with pytest.raises(ValueError, match="envelope"):
            await check_capacity(node, None, device, {**report, "window_probe": high})
    assert (await check_capacity(node, None, device, report))["projected"] == 1800


@pytest.mark.parametrize(
    "mode,changed", [("clock-30", False), ("airflow-30", False), ("clock-30", True)]
)
async def test_second_release_signed_window_and_original_recovery(
    native_link, mode, changed, monkeypatch
):
    peer, _, _, service, target = native_link
    collect_before_restore(service, monkeypatch)
    peer_sources(peer, files=station(wide=True), first_instance=2020, allocated_count=600)
    install_budget_peer(peer)
    files = peer.files.copy()
    original, _ = ParameterApplication(files[3], files[11], files[12]).compile()
    expected, _ = compile_monitor(files, 2020, compact_window=True, window_probe=mode)
    for image in (original, expected):
        peer.decode_image(image)
    cap = await service.capture(**target, operation_id="snapshot-before-window")
    source = dict(
        capture_id=cap["id"],
        snapshot_sha256=cap["snapshot_evidence_sha256"],
    )
    options = ClockMonitorReview(
        **target,
        **source,
        **OPTIONS,
        first_instance=2020,
        window_probe=mode,
        compact_window=True,
        operation_id="review-compact-window",
    )
    plan = await review(service, options)
    assert plan["live_review"]["confirmed_absent"] == 600
    assert plan["live_review"]["capacity"]["projected"] == 1800
    assert compact_diagnostic(plan["compilation"])
    body = {k: v for k, v in plan.items() if k not in ("token", "review_sha256")}
    with pytest.raises(ValueError, match="review has changed"):
        validate_review(
            dict(
                body=body,
                digest=seal(body),
                options=options.model_copy(update={"compact_window": False}),
            )
        )
    peer.extra_command = changed
    req = MonitorApply(
        operation_id="compact-window-transfer",
        token=plan["token"],
        review_sha256=plan["review_sha256"],
        monitor_confirmed=True,
        application_transfer_confirmed=True,
    )
    result = await service.apply_reviewed(req, default_edit=False, inline_kind="inline-monitor")
    assert not result["pending"]
    if changed:
        assert result["result"]["status"] == "not_sent"
        assert peer.files[3] == files[3] and ("state", "start-restore") not in peer.events
        assert any(
            "Auto" in str(err) or "SYSTEM-MODE" in str(err) for err in result["result"]["errors"]
        )
        return
    outcome = result["result"]
    assert outcome["status"] == "verified", outcome["errors"]
    assert not outcome["preservation"]["runtime_sampling_verified"]
    assert outcome["diagnostic_execution"]["network_inputs"]["status"] == "owner-check-required"
    assert peer.files[3] == expected
    assert peer.decode_image.cache_info().misses == 2
    assert MoiIdentity(peer.files[3]).data == MoiIdentity(expected).data
    restore = await service.preview_snapshot_restore(
        **target,
        operation_id="compact-window-restore-review",
        restore_capture_id=cap["id"],
        restore_snapshot_sha256=cap["snapshot_evidence_sha256"],
    )
    returned = await service.apply_snapshot_restore(
        operation_id="restore-before-compact",
        token=restore["token"],
        review_sha256=restore["review_sha256"],
        historical_application_confirmed=True,
        application_transfer_confirmed=True,
    )
    assert returned["result"]["status"] == "verified", returned["result"]
    assert MoiIdentity(peer.files[3]).data == MoiIdentity(original).data
    assert peer.files[3] == original
    assert peer.decode_image.cache_info().misses == 2
