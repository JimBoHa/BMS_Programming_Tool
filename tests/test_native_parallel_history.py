"""Exercise fan history with a loopback peer. Hardware operation remains unverified."""

from copy import deepcopy
from types import MethodType

import pytest
from bms_tool import native_inline_monitor_transfer as monitor
from bms_tool import native_parallel_cycle_copy as copies
from bms_tool import native_parallel_history as history
from bms_tool import native_parallel_totals as totals
from bms_tool.moi_identity import sha
from bms_tool.mstp import header_crc
from bms_tool.native_inline_monitor import compile_monitor

from . import test_native_inline_grouped as group
from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_parallel_cycle_copy import advance, verify
from .test_native_parallel_observation import accepted
from .test_native_parallel_totals import target_with_counter


async def prepared(link, monkeypatch, *, mode="clock-30", persist=True, **target):
    peer, service, base, values, _ = await target_with_counter(link, **target)
    group.collect_before_restore(service, monkeypatch)
    original = dict(peer.files)
    advance(values)
    check = await totals.review(service, base)
    options = monitor.ClockMonitorReview(
        **base.model_dump(),
        parallel_fan=True,
        compact_window=True,
        window_probe=mode,
        paired_allocation_reads=True,
        first_instance=group.FIRST,
        fan_history_binding_sha256=check["copy_binding_sha256"],
    )
    diagnostic, _ = compile_monitor(
        original, group.FIRST, parallel_fan=True, compact_window=True, window_probe=mode
    )
    expected = copies.carry(diagnostic, check["points"])
    recovery = copies.carry(group.restore.merged(original)[0], check["points"])
    verify(original, recovery, values)
    peer.decode_image(expected)
    emulate_persistence(peer, persist)
    return peer, service, options, values, original, expected, recovery


def emulate_persistence(peer, persist):
    before = peer.do_ReinitializeDeviceRequest

    async def restore(self, request):
        await before(request)
        if str(request.reinitializedStateOfDevice) == "end-restore" and persist:
            # Model firmware that rebuilds the four fixture slots from the file it received.
            # A second test explicitly retains the old slots across restart.
            app = self.decode_image(self.files[3])
            fields = group.restore.records(app)
            saved = bytearray(self.files[12][:-20])
            for cls, instance in ((239, 813), (242, 812)):
                for pid in (15, 33):
                    value = app.reader.scalar(fields[cls << 22 | instance], pid)
                    raw = value.to_bytes(4, "big")
                    saved.extend(raw + bytes([header_crc(raw) ^ 255]))
            self.files[12] = bytes(saved)

    peer.do_ReinitializeDeviceRequest = MethodType(restore, peer)


async def install(service, plan, *, confirm=True):
    request = accepted(plan).model_copy(update={"fan_history_confirmed": confirm})
    return await service.apply_reviewed(request, default_edit=False, inline_kind=monitor.KIND)


@pytest.mark.asyncio
async def test_monitor_with_current_history(native_link, monkeypatch):
    peer, service, options, _, files, candidate, original = await prepared(native_link, monkeypatch)
    plan = await monitor.review(service, options)
    proof = plan["compilation"]["fan_history"]
    assert plan["payload_sha256"] == sha(candidate) == proof["result_sha256"]
    assert proof["recovery_sha256"] == sha(original)
    assert peer.files == files
    assert ("state", "start-restore") not in peer.events
    receipt = await install(service, plan)
    assert receipt["result"]["status"] == "verified", receipt["result"]
    assert receipt["result"]["fan_history_readback"]["matched"] is True
    assert receipt["intent"]["fan_history_preflight"]["matched"] is True
    assert peer.files[3] == monitor.reconstruct(service, receipt["intent"]) == candidate
    assert service.storage.load(options.capture_id)[1] == files
    assert service.storage.load(receipt["intent"]["backup_id"])[1] == files
    assert peer.events.count(("state", "start-restore")) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["review", "confirmation", "apply", "retained"])
async def test_no_stale_monitor_or_inferred_confirmation(native_link, monkeypatch, phase):
    peer, service, options, values, files, _, _ = await prepared(native_link, monkeypatch)
    if phase == "review":
        advance(values)
        with pytest.raises(ValueError, match="Fan activity"):
            await monitor.review(service, options)
    else:
        plan = await monitor.review(service, options)
        if phase == "confirmation":
            with pytest.raises(ValueError, match="fan history"):
                await install(service, plan, confirm=False)
        else:
            if phase == "retained":
                service.plans[plan["token"]]["body"]["compilation"]["fan_history"][
                    "result_sha256"
                ] = "0" * 64
                with pytest.raises(ValueError):
                    await install(service, plan)
            else:
                advance(values)
                result = await install(service, plan)
                assert result["intent"] is None
                assert result["result"]["status"] == "not_sent"
                assert result["result"]["may_have_applied"] is False
                assert "fan totals" in str(result["result"]["errors"])
    assert ("state", "start-restore") not in peer.events
    assert peer.files == files
    assert not service.storage.receipts()


@pytest.mark.asyncio
async def test_old_saved_totals_do_not_qualify_even_when_live_reads_agree(native_link, monkeypatch):
    peer, service, options, _, _, _, _ = await prepared(native_link, monkeypatch, persist=False)
    receipt = await install(service, await monitor.review(service, options))
    assert receipt["pending"] and receipt["result"]["status"] == "unknown"
    assert peer.events.count(("state", "start-restore")) == 1


async def return_plan(service, options, receipt, binding=None):
    return await service.preview_snapshot_restore(
        **options.model_dump(include={"router", "device", "address", "dnet"}),
        operation_id="paired-return-review",
        restore_capture_id=options.capture_id,
        restore_snapshot_sha256=options.snapshot_sha256,
        fan_history_binding_sha256=binding or options.fan_history_binding_sha256,
        fan_monitor_receipt_id=receipt["intent"]["id"],
    )


async def apply_return(service, plan, confirm=True):
    return await service.apply_snapshot_restore(
        operation_id="paired-return-apply",
        token=plan["token"],
        review_sha256=plan["review_sha256"],
        historical_application_confirmed=True,
        application_transfer_confirmed=True,
        fan_history_confirmed=confirm,
    )


@pytest.mark.asyncio
async def test_restore_only_the_paired_monitor_with_recent_fan_totals(native_link, monkeypatch):
    peer, service, options, values, original, diagnostic, recovery = await prepared(
        native_link, monkeypatch, mode="airflow-30"
    )
    plan = await monitor.review(service, options)
    first = await install(service, plan)
    assert first["result"]["status"] == "verified", first["result"]
    peer.decode_image(recovery)
    restoring = await return_plan(service, options, first)
    assert restoring["payload_sha256"] == sha(recovery)
    assert restoring["compilation"]["fan_history"]["recovery_sha256"] == sha(recovery)
    assert restoring["compilation"]["difference"]["removed_records"] > 0
    assert peer.files[3] == diagnostic and peer.events.count(("state", "start-restore")) == 1
    returned = await apply_return(service, restoring)
    assert returned["result"]["status"] == "verified", returned["result"]
    assert returned["result"]["fan_history_readback"]["matched"] is True
    assert returned["result"]["preservation"]["restored_with_measured_fan_history"] is True
    assert (
        returned["result"]["preservation"]["restored_application_matches_retained_source"] is False
    )
    assert group.restore.reconstruct_intent(service.storage, returned["intent"]) == recovery
    assert peer.files[3] == recovery
    verify(original, peer.files[3], values)
    assert service.storage.load(options.capture_id)[1] == original
    assert peer.events.count(("state", "start-restore")) == 2
    for key in ("fan_history_confirmed", "fan_history_preflight"):
        changed = deepcopy(returned["intent"])
        del changed[key]
        with pytest.raises(ValueError):
            group.restore.reconstruct_intent(service.storage, changed)
    with pytest.raises(ValueError):
        await apply_return(service, restoring)
    assert peer.events.count(("state", "start-restore")) == 2


@pytest.mark.asyncio
async def test_later_cycle_needs_fresh_history_and_review_at_both_steps(native_link, monkeypatch):
    import gc

    peer, service, options, values, files, _, _ = await prepared(
        native_link, monkeypatch, model="MS-VMA1630-0", release="6.2.2.6"
    )
    first = await install(service, await monitor.review(service, options))
    assert first["result"]["status"] == "verified", first["result"]
    advance(values)
    with pytest.raises(ValueError, match="Fan activity"):
        await return_plan(service, options, first)
    request = totals.FanTotalsReview(
        **options.model_dump(include=set(totals.FanTotalsReview.model_fields))
    )
    recent = await totals.review(service, request)
    binding = recent["copy_binding_sha256"]
    plan = await return_plan(service, options, first, binding)
    with pytest.raises(ValueError, match="fan history"):
        await apply_return(service, plan, confirm=False)
    plan = await return_plan(service, options, first, binding)
    advance(values)
    missed = await apply_return(service, plan)
    assert missed["intent"] is None and missed["result"]["status"] == "not_sent"
    assert "fan totals" in str(missed["result"]["errors"])
    assert peer.events.count(("state", "start-restore")) == 1
    # Both endpoints share one event loop. Collect the discarded plans before
    # opening the next response window, keeping the peer deadline unchanged.
    gc.collect()
    latest = await totals.review(service, request)
    new = await return_plan(service, options, first, latest["copy_binding_sha256"])
    expected = copies.carry(group.restore.merged(files)[0], latest["points"])
    peer.decode_image(expected)
    returned = await apply_return(service, new)
    assert returned["result"]["status"] == "verified", returned["result"]
    assert peer.files[3] == expected
    verify(files, peer.files[3], values)
    assert peer.events.count(("state", "start-restore")) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change", ["one-sample", "wrong-type", "range", "target", "release", "invalid-source"]
)
async def test_closed_pair_reconstruction(native_link, change):
    _, service, base, values, _ = await target_with_counter(native_link)
    advance(values)
    source, files = service.check_capture(base)
    read = await totals.review(service, base)
    evidence = history.checked_history(source, files, read["samples"], read["copy_binding_sha256"])
    samples = deepcopy(read["samples"])
    if change == "one-sample":
        samples.pop()
    if change == "wrong-type":
        samples[1]["fan_status"]["changes"] = True
    if change == "range":
        samples[0]["fan_command"]["seconds"] = 1 << 32
    if change == "target":
        source["target"] = {**source["target"], "address": "other"}
    if change == "release":
        source["identity"] = {**source["identity"], "firmware-revision": "unqualified"}
    if change == "invalid-source":
        source["evidence_sha256"] = "0" * 64
    with pytest.raises(ValueError):
        history.checked_history(source, files, samples, read["copy_binding_sha256"])
    assert not evidence["authorizes_transfer"] and not service.storage.receipts()


@pytest.mark.asyncio
async def test_sampling_reopens_measured_history_on_both_legs(native_link, monkeypatch):
    import gc

    peer, service, options, _, original, _, recovery = await prepared(
        native_link, monkeypatch, mode="airflow-30"
    )
    target = native_link[-1]
    plan = await monitor.review(service, options)
    first = await install(service, plan)
    assert first["result"]["status"] == "verified", first["result"]
    trial = first["intent"]
    graph = trial["compilation"]
    with monkeypatch.context() as local:
        group.timed_peer(
            peer,
            group.check.selection(graph),
            local,
            mode="airflow-30",
            registers=graph["window_probe"]["samples"],
        )
        gc.collect()
        recorded = await group.check.observe(
            service,
            group.check.ObserveWindow(
                **target, operation_id="measured-window", receipt_id=trial["id"], method="registers"
            ),
        )
        assert recorded["comparison"]["status"] == "matched"
    peer.decode_image(recovery)
    returning = await return_plan(service, options, first)
    returned = await apply_return(service, returning)
    assert returned["result"]["status"] == "verified", returned["result"]
    shape = group.proof.application_shape(group.restore.merged(peer.files)[1])
    assert group.proof.application_shape(group.restore.merged(original)[1]) != shape

    def reopen(a, b, current=None):
        current = peer.files if current is None else current
        return group.proof.pair(
            service,
            trial["target"],
            trial["identity"],
            "airflow-30",
            a,
            b,
            group.proof.application_shape(group.restore.merged(current)[1]),
            newer=current,
        )

    result = reopen(first, returned)
    cycle = result["carried_fan_cycles"]
    assert cycle["cycles"] == 1 and cycle["fan_status"]["elapsed_delta"] == 144
    assert "intervening_fan_cycles" not in result
    # Comparing only with the initial backup could hide an intervening reset.
    with pytest.raises(ValueError, match="complete cycles"):
        reopen(first, returned, original)
    later = peer.files.copy()
    data = bytearray(later[12])
    for offset, delta in zip(range(len(data) - 20, len(data), 5), (2, 83, 2, 81), strict=True):
        value = int.from_bytes(data[offset : offset + 4], "big") + delta
        raw = value.to_bytes(4, "big")
        data[offset : offset + 5] = raw + bytes([header_crc(raw) ^ 255])
    later[12] = bytes(data)
    further = reopen(first, returned, later)
    assert further["carried_fan_cycles"] == cycle
    assert further["intervening_fan_cycles"]["cycles"] == 1
    assert further["intervening_fan_cycles"]["fan_status"]["elapsed_delta"] == 81
    for leg in range(2):
        wrong = deepcopy((first, returned))
        wrong[leg]["result"]["fan_history_readback"]["matched"] = False
        with pytest.raises(ValueError, match="live counter readbacks"):
            reopen(*wrong)
        wrong = deepcopy((first, returned))
        wrong[leg]["result"]["verification_capture_id"] = options.capture_id
        with pytest.raises(ValueError):
            reopen(*wrong)
    altered = deepcopy(returned)
    altered["intent"]["compilation"]["fan_monitor_receipt_id"] = returned["intent"]["id"]
    with pytest.raises(ValueError, match="paired fan diagnostic"):
        reopen(first, altered)
    assert service.storage.load(options.capture_id)[1] == original
    assert peer.events.count(("state", "start-restore")) == 2
