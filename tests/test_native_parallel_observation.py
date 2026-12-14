"""Authored fan proofs, controls and failures. No production endpoints or captures."""

from types import MethodType, SimpleNamespace

import pytest
from bacpypes3.apdu import ReadPropertyACK
from bacpypes3.basetypes import PriorityArray, PriorityValue, StatusFlags
from bacpypes3.constructeddata import Any
from bacpypes3.primitivedata import Boolean, CharacterString, Enumerated, Real, Unsigned
from bms_tool import native_inline_monitor_transfer as monitor
from bms_tool.moi_identity import MoiIdentity
from bms_tool.native_inline_monitor import compile_monitor
from bms_tool.native_inline_window import compact_diagnostic
from bms_tool.native_inputs import archive, encoded, replace_properties

from . import test_native_inline_grouped as group
from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_grouped import joined
from .test_native_inline_monitor import observation_peer
from .test_native_parallel_reheat import FIRST, sample
from .test_native_window_observation import install_budget_peer


@pytest.mark.parametrize("mode", ["clock-30", "airflow-30"])
def test_explicit_fan_profile_preserves_all_output_wires(mode):
    files = sample(source=joined)
    common = dict(window_probe=mode, compact_window=True)
    with pytest.raises(ValueError):
        compile_monitor(files, FIRST, **common)
    image, report = compile_monitor(files, FIRST, parallel_fan=True, **common)
    assert compact_diagnostic(report)
    assert report["parallel_fan"] is True
    assert report["points"]["fan_status"] == "binary-input,812"
    assert report["points"]["fan_command"] == "binary-output,813"
    assert report["window_probe"]["controls_outputs"] is False
    source, observed = MoiIdentity(files[3]), MoiIdentity(image)
    root = report["root"]
    before, after = [
        app.reader.diagram(root, retained_activity_refs=True) for app in (source, observed)
    ]
    assert before["connections"] == after["connections"][: len(before["connections"])]
    assert all(
        w["target_ref"] not in {b["ref"] for b in before["blocks"]}
        for w in after["connections"][len(before["connections"]) :]
    )


@pytest.mark.parametrize(
    "opts",
    [
        {},
        {"window_probe": "airflow-edge"},
        {"window_probe": "clock-30"},
        {"window_probe": "airflow-30", "compact_window": True, "window_revision": 1},
    ],
)
def test_parallel_fan_requires_independent_full_window(opts):
    with pytest.raises(ValueError, match="parallel fan"):
        compile_monitor(sample(), FIRST, parallel_fan=True, **opts)


def serve_fan(peer):
    direct = peer.do_ReadPropertyRequest
    peer.changes = {}
    peer.seen = []

    async def properties(self, req):
        key = (int(req.objectIdentifier[0]), int(req.objectIdentifier[1]))
        pid = int(req.propertyIdentifier)
        if key in ((3, 812), (4, 813)):
            is_input = key[0] == 3
            slots = [PriorityValue(null=()) for _ in range(15)] + [PriorityValue(enumerated=0)]
            values = {
                77: CharacterString("SF-S" if is_input else "SF-C"),
                31: CharacterString("UI IN2" if is_input else "BO OUT1"),
                81: Boolean(False),
                103: Enumerated(0),
                111: StatusFlags([0, 0, 0, 0]),
                85: Enumerated(0),
                84: Enumerated(0),
                4: CharacterString("On"),
                46: CharacterString("Off"),
                931: Enumerated(83),
                **(
                    {519: Unsigned(2)}
                    if is_input
                    else {990: Unsigned(1), 518: Enumerated(0), 87: PriorityArray(slots)}
                ),
            }
            self.seen.append((key[0], pid))
            value = self.changes.get((key[0], pid), values[pid])
        elif key in ((1, 16), (1, 17)) and pid == 85:
            value = Real(0)
        else:
            return await direct(req)
        await self.response(
            ReadPropertyACK(
                context=req,
                objectIdentifier=req.objectIdentifier,
                propertyIdentifier=req.propertyIdentifier,
                propertyValue=Any(value),
            )
        )

    peer.do_ReadPropertyRequest = MethodType(properties, peer)


def prepare(peer, *, allocated_count=1200):
    observation_peer(peer, "", first_instance=group.FIRST, allocated_count=allocated_count)
    group.serve_inputs(peer)
    install_budget_peer(peer)
    peer.budget[863] = 210000
    peer.files = sample("FX-PCV1630-0", source=joined)
    serve_fan(peer)
    peer.do_ReadPropertyMultipleRequest = MethodType(group.absent, peer)


async def proposal(service, target, tag="review-fan-clock"):
    source = await group.capture(service, target, tag)
    options = monitor.ClockMonitorReview(
        **target,
        **source,
        first_instance=group.FIRST,
        paired_allocation_reads=True,
        parallel_fan=True,
        compact_window=True,
        window_probe="clock-30",
        operation_id=tag,
    )
    return options


def accepted(plan):
    return monitor.MonitorApply(
        operation_id="parallel-clock-observation",
        token=plan["token"],
        review_sha256=plan["review_sha256"],
        monitor_confirmed=True,
        application_transfer_confirmed=True,
    )


@pytest.mark.asyncio
async def test_verified_parallel_monitor_transfer_and_original_return(native_link, monkeypatch):
    peer, _, _, service, target = native_link
    prepare(peer)
    group.collect_before_restore(service, monkeypatch)
    baseline = group.restore.merged(peer.files)[0]
    options = await proposal(service, target)
    image, graph = compile_monitor(
        peer.files, group.FIRST, parallel_fan=True, compact_window=True, window_probe="clock-30"
    )
    # Match the other native transfer peers. Decode the exact expected bytes
    # outside the 100 ms reply deadline. A different payload still misses.
    peer.decode_image(image)
    plan = await monitor.review(service, options)
    assert plan["compilation"] == graph
    assert plan["parallel_fan"] is True
    assert plan["live_review"]["values"]["fan_command"] == 0
    assert plan["live_review"]["values"]["fan_status"] == 0
    before = peer.decode_image.cache_info()
    result = await service.apply_reviewed(
        accepted(plan), default_edit=False, inline_kind=monitor.KIND
    )
    assert result["result"]["status"] == "verified", result["result"]
    after = peer.decode_image.cache_info()
    assert after.misses == before.misses and after.hits > before.hits
    assert result["intent"]["parallel_fan"] is True
    assert monitor.reconstruct(service, result["intent"]) == image == peer.files[3]
    with pytest.raises(ValueError):
        monitor.reconstruct(service, {**result["intent"], "parallel_fan": False})
    assert peer.seen.count((4, 87)) >= 4 and peer.seen.count((3, 85)) >= 4
    source = dict(capture_id=options.capture_id, snapshot_sha256=options.snapshot_sha256)
    await group.original(service, peer, target, "parallel", source, baseline)


@pytest.mark.asyncio
async def test_live_profile_rejects_incorrect_points_and_ownership(native_link):
    peer, _, _, service, target = native_link
    prepare(peer)
    options = await proposal(service, target, "check-fan-fields")
    # Fail at the opening station check. No allocation requests or file writes.
    mark = len(peer.events)
    for kind, pid, value in [
        (3, 77, CharacterString("SF-C")),
        (4, 77, CharacterString("SF-S")),
        (3, 31, CharacterString("UI IN1")),
        (4, 31, CharacterString("BO OUT3")),
        (4, 990, Unsigned(3)),
        (3, 519, Unsigned(1)),
        (4, 518, Enumerated(1)),
        (3, 931, Enumerated(87)),
        (4, 931, Enumerated(0)),
        (3, 84, Enumerated(1)),
        (4, 84, Enumerated(1)),
        (3, 46, CharacterString("Closed")),
        (4, 4, CharacterString("Off")),
        (3, 81, Boolean(True)),
        (4, 81, Boolean(True)),
        (4, 103, Enumerated(1)),
        (3, 103, Enumerated(1)),
        (3, 111, StatusFlags([0, 1, 0, 0])),
        (4, 111, StatusFlags([0, 0, 1, 0])),
        (3, 85, Enumerated(1)),
        (4, 85, Enumerated(1)),
        (4, 87, PriorityArray([PriorityValue(null=()) for _ in range(16)])),
    ]:
        peer.changes = {(kind, pid): value}
        with pytest.raises(ValueError, match="parallel fan"):
            await monitor.review(service, options)
    assert peer.events[mark:] == [] and peer.clearance_reads == []


@pytest.mark.asyncio
async def test_fan_override_after_review_blocks_dispatch(native_link):
    peer, _, _, service, target = native_link
    prepare(peer)
    original = peer.files[3]
    options = await proposal(service, target, "priority-review")
    plan = await monitor.review(service, options)
    slots = [PriorityValue(null=()) for _ in range(15)] + [PriorityValue(enumerated=0)]
    slots[7] = PriorityValue(enumerated=0)
    peer.changes = {(4, 87): PriorityArray(slots)}
    mark = len(peer.events)
    reply = await service.apply_reviewed(
        accepted(plan), default_edit=False, inline_kind=monitor.KIND
    )
    assert not reply["pending"] and reply["result"]["status"] == "not_sent"
    assert not reply["result"]["may_have_applied"]
    assert any(
        "parallel fan needs an inactive automatic output" in x for x in reply["result"]["errors"]
    )
    assert peer.files[3] == original
    assert not any(
        event == ("state", "start-restore") or event[0] == "write" for event in peer.events[mark:]
    )


@pytest.mark.asyncio
async def test_budget_cannot_be_borrowed_by_an_inline_or_unproven_fan():
    from bms_tool.native_inline_window import check_capacity

    _, r = compile_monitor(
        sample(source=joined),
        FIRST,
        window_probe="airflow-30",
        compact_window=True,
        parallel_fan=True,
    )
    identity = {"device": "device,1", "firmware-revision": "6.2.0.1054"}
    resources = r["window_probe"]["resources"]
    free = r["expanded_increase"] + 1

    async def read(session, device, pid, kind):
        return Unsigned({1291: 3000, 1292: 1300, 863: free}[pid])

    native = SimpleNamespace(input_atomic=read)
    resources.update(root_members=200, records=r["new_records"] + 1300, root_bytes=5500)
    result = await check_capacity(native, {}, identity, r)
    assert result["projected"] == resources["records"]
    assert not result["runtime_fit_proven"]
    free -= 1
    with pytest.raises(ValueError, match="space"):
        await check_capacity(native, {}, identity, r)
    free += 1
    with pytest.raises(ValueError, match="envelope"):
        await check_capacity(native, {}, identity, {**r, "parallel_fan": False})
    for name in ("root_members", "root_bytes", "records"):
        resources[name] += 1
        with pytest.raises(ValueError, match="envelope"):
            await check_capacity(native, {}, identity, r)
        resources[name] -= 1


@pytest.mark.parametrize(
    "cid,pid,wrong",
    [
        (239, 990, Boolean(True)),
        (242, 519, Enumerated(2)),
        (528, 74, Enumerated(2)),
        (529, 931, Unsigned(647)),
        (529, 3113, Enumerated(1)),
    ],
)
def test_rejects_retyped_or_active_default_fan_pins(cid, pid, wrong):
    files = sample(source=joined)
    app = MoiIdentity(files[3])
    row = next(
        r
        for r in app.records
        if r["class_id"] == cid
        and pid in r["properties"]
        and app.reader.scalar(r, 2390) in ("SF-S", "SF-C", None)
        and (cid < 500 or app.reader.scalar(r, 931) == 647)
    )
    rewritten = archive(
        app,
        [
            replace_properties(app, r, {pid: encoded(wrong)})
            if r is row
            else app.data[r["offset"] : r["end_offset"]]
            for r in app.records
        ],
    )
    with pytest.raises(ValueError, match="fan"):
        compile_monitor(
            {**files, 3: rewritten},
            FIRST,
            parallel_fan=True,
            window_probe="clock-30",
            compact_window=True,
        )
