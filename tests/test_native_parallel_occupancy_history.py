"""Independent fan and local temporary occupancy history on an authored BACnet peer."""

import struct
from copy import deepcopy
from types import MethodType

import pytest
from bacpypes3.apdu import ReadPropertyACK
from bacpypes3.basetypes import PriorityArray, PriorityValue, StatusFlags
from bacpypes3.constructeddata import Any
from bacpypes3.primitivedata import Boolean, CharacterString, Enumerated, ObjectIdentifier, Unsigned
from bms_tool import native_parallel_history as history
from bms_tool import native_parallel_totals as totals
from bms_tool.moi_identity import MoiIdentity, seal, sha
from bms_tool.mstp import header_crc
from bms_tool.native_inline_monitor import record
from bms_tool.native_inputs import archive, encoded
from bms_tool.native_snapshot_restore import merged, records

from . import test_native_grouped_fan_history as group
from . import test_native_parallel_history as paired
from . import test_native_parallel_totals as counters
from .test_native_applications import native_link as native_link  # noqa: F401


def slot(n):
    raw = n.to_bytes(4, "big")
    return raw + bytes([header_crc(raw) ^ 255])


def with_occupancy(files, name="ZN-TOCC"):
    app = MoiIdentity(files[3])
    rows = [app.data[r["offset"] : r["end_offset"]] for r in app.records]
    rows.append(record(168, 974, 5, "controller/timed", {2390: encoded(CharacterString(name))}))
    data = {**files, 3: archive(app, rows)}
    for pid, value in ((15, 6), (33, 223)):
        data[11] += struct.pack(">HIHBBHHH", 16, 5 << 22 | 974, pid, 0x6F, 2, 168, len(data[12]), 0)
        data[12] += slot(value)
    return data


def simulate(peer, persist):
    old = peer.do_ReinitializeDeviceRequest

    async def save(self, request):
        await old(request)
        if str(request.reinitializedStateOfDevice) == "end-restore" and persist:
            app = self.decode_image(self.files[3])
            current = records(app)
            points = [(239, 813), (242, 812), (168, 974)]
            if getattr(self, "command_only", False):
                points.remove((242, 812))
            data = self.files[12][: -10 * len(points)]
            for cls, instance in points:
                for pid in (15, 33):
                    data += slot(app.reader.scalar(current[cls << 22 | instance], pid))
            self.files[12] = data

    peer.do_ReinitializeDeviceRequest = MethodType(save, peer)


async def exercise(
    link, monkeypatch, *, combined=False, timer_only=False, unchanged=False, interlock=None
):
    setup = counters.target_with_counter

    async def prepare(*args, **kwargs):
        peer, native, opts, values, seen = await setup(*args, **kwargs)
        peer.files = with_occupancy(peer.files)
        if timer_only:
            peer.files[12] = peer.files[12][:-5] + slot(0)
        before = peer.do_ReadPropertyRequest
        slots = [PriorityValue(null=()) for _ in range(15)] + [PriorityValue(enumerated=0)]

        async def read(self, req):
            if tuple(req.objectIdentifier) != (5, 974):
                return await before(req)
            value = {
                75: ObjectIdentifier((5, 974)),
                77: CharacterString("ZN-TOCC"),
                15: Unsigned(6 if timer_only or unchanged else 8),
                33: Unsigned(223 if unchanged else 311),
                85: Enumerated(0),
                81: Boolean(False),
                103: Enumerated(0),
                87: PriorityArray(slots),
                111: StatusFlags([0, 0, 0, 0]),
            }[int(req.propertyIdentifier)]
            await self.response(
                ReadPropertyACK(
                    context=req,
                    objectIdentifier=req.objectIdentifier,
                    propertyIdentifier=req.propertyIdentifier,
                    propertyValue=Any(value),
                )
            )

        peer.do_ReadPropertyRequest = MethodType(read, peer)
        return peer, native, opts, values, seen

    monkeypatch.setattr(counters, "target_with_counter", prepare)
    if timer_only or unchanged:
        monkeypatch.setattr(group, "advance", lambda values: None)
    monkeypatch.setattr(paired, "emulate_persistence", simulate)
    return await group.selected(
        link,
        monkeypatch,
        include_occupancy=True,
        combined=combined,
        unchanged=unchanged,
        interlock=interlock,
    )


@pytest.mark.parametrize(
    "combined,timer_only",
    [(False, False), (True, False), (True, True)],
    ids=["False", "True", "timer-only"],
)
async def test_grouped_install_and_return_preserve_all_six_totals(
    native_link, monkeypatch, combined, timer_only
):
    peer, _, _, native, _ = native_link
    req, plan, expected, _ = await exercise(
        native_link, monkeypatch, combined=combined, timer_only=timer_only
    )
    assert peer.events.count(("state", "start-restore")) == (0 if combined else 4)
    original = dict(peer.files)
    proof = plan["compilation"]["fan_history"]
    assert proof["measurement"]["points"][totals.OCCUPANCY]["live"] == {
        "changes": 6 if timer_only else 8,
        "seconds": 311,
    }
    if timer_only:
        rows = proof["measurement"]["points"]
        assert rows[totals.OCCUPANCY]["saved"] == {"changes": 6, "seconds": 0}
        assert all(rows[name]["live"] == rows[name]["saved"] for name in totals.POINTS)
    actual = await group.install(native, plan, True)
    assert actual["result"]["status"] == "verified", actual["result"]
    assert actual["result"]["fan_history_readback"]["matched"]
    assert group.grouped.reconstruct(native, actual["intent"]) == expected == peer.files[3]
    recovery = paired.copies.carry(merged(original)[0], proof["measurement"]["points"])
    peer.decode_image(recovery)
    candidate = await paired.return_plan(native, req, actual)
    assert candidate["payload_sha256"] == sha(recovery)
    returned = await paired.apply_return(native, candidate)
    assert returned["result"]["status"] == "verified", returned["result"]
    assert returned["result"]["fan_history_readback"]["matched"]
    assert native.storage.load(req.capture_id)[1] == original
    assert peer.files[3] == recovery
    history.verify_saved(peer.files, actual["intent"]["identity"], proof)


def original(model="MS-VMA1630-0", release="6.2.2.6", *, name="ZN-TOCC"):
    from .test_native_parallel_grouped import inputs

    identity, _, opts, trials = inputs(model, release)
    files = with_occupancy(counters.files(model=model), name)
    app = merged(files)[1]
    identity["object-name"] = app.summary()["name"]
    trials["original_shape"] = group.tools.proof.application_shape(app)
    capture = {"id": "a" * 32, "target": {}, "identity": identity, "evidence_sha256": "d" * 64}
    return files, capture, opts, trials


@pytest.mark.parametrize("model", ["MS-VMA1630-0", "FX-PCV1630-0"])
@pytest.mark.parametrize("release", ["6.2.0.1054", "6.2.2.6"])
def test_six_totals_only_on_explicit_request_and_idle_values(model, release):
    files, capture, opts, trials = original(model, release)
    identity = capture["identity"]
    output, graph = group.grouped.compile_grouped(identity, files, opts, trials)
    assert set(totals.retained(files, identity)[0]) == set(totals.POINTS)
    points, saved, digest = totals.retained(files, identity, include_occupancy=True)
    assert points[totals.OCCUPANCY] == "binary-value,974"
    live = {
        k: {"changes": v["changes"] + 2, "seconds": v["seconds"] + 11} for k, v in saved.items()
    }
    samples = [live, deepcopy(live)]
    rows, status = totals.compare(points, saved, samples)
    assert status == "live_ahead"
    evidence = totals.binding(capture, digest, rows, status, samples)
    assert history.checked_history(capture, files, samples, seal(evidence)) == evidence
    image, connected = history.grouped_copy(capture, files, evidence, output, graph)
    assert connected["old_wires_replaced"] == 0
    app = MoiIdentity(image)
    assert app.reader.scalar(records(app)[168 << 22 | 974], 15) == 8
    assert app.reader.scalar(records(app)[168 << 22 | 974], 33) == 234
    with pytest.raises(ValueError):
        history.verify_saved(files, identity, connected["fan_history"])
    samples[-1][totals.OCCUPANCY]["changes"] += 2
    with pytest.raises(ValueError):
        history.checked_history(capture, files, samples, seal(evidence))


@pytest.mark.parametrize("changes, seconds", [(7, 240), (4, 250), (8, 223), (8, 220), (6, 225)])
def test_partial_or_reset_occupancy_history_excluded(changes, seconds):
    files, capture, _, _ = original()
    points, saved, _ = totals.retained(files, capture["identity"], include_occupancy=True)
    live = {
        k: {"changes": v["changes"] + 2, "seconds": v["seconds"] + 11} for k, v in saved.items()
    }
    live[totals.OCCUPANCY] = {"changes": changes, "seconds": seconds}
    assert totals.compare(points, saved, [live, live])[1] == "diverged"


def test_completed_fan_cycles_leave_both_occupancy_fields_intact():
    files, capture, _, _ = original()
    points, saved, digest = totals.retained(files, capture["identity"], include_occupancy=True)
    live = deepcopy(saved)
    for k in totals.POINTS:
        live[k]["changes"] += 2
        live[k]["seconds"] += 19
    pair = [live, deepcopy(live)]
    rows, status = totals.compare(points, saved, pair)
    assert status == "live_ahead"
    assert totals.compare(points, saved, [saved, live])[1] == "unstable"
    proof = totals.binding(capture, digest, rows, status, pair)
    assert history.checked_history(capture, files, pair, seal(proof)) == proof
    original_image, app, *_ = merged(files)
    patch = paired.copies.edits(app, rows)
    unchanged = {k for k, (before, after) in patch.items() if before == after}
    assert unchanged == {(168 << 22 | 974, pid) for pid in (15, 33)}
    assert len(patch) == 6
    copied = MoiIdentity(paired.copies.carry(original_image, rows))
    assert records(copied)[168 << 22 | 974]["sha256"] == records(app)[168 << 22 | 974]["sha256"]
    for key in totals.POINTS:
        for field in totals.FIELDS:
            partial = deepcopy(live)
            partial[key][field] = saved[key][field]
            assert totals.compare(points, saved, [partial, partial])[1] == "diverged"
            with pytest.raises(ValueError):
                history.checked_history(capture, files, [partial, partial], seal(proof))
    for key in totals.FIELDS:
        changed = deepcopy(live)
        changed[totals.OCCUPANCY][key] += 1
        assert totals.compare(points, saved, [changed] * 2)[1] == "diverged"
        with pytest.raises(ValueError):
            history.checked_history(capture, files, [changed] * 2, seal(proof))


def test_idle_timer_only_requires_five_matching_totals_and_two_equal_reads():
    files, capture, _, _ = original()
    files[12] = files[12][:-5] + slot(0)
    points, saved, digest = totals.retained(files, capture["identity"], include_occupancy=True)
    live = deepcopy(saved)
    live[totals.OCCUPANCY]["seconds"] = 74231
    pair = [deepcopy(live), deepcopy(live)]
    rows, status = totals.compare(points, saved, pair)
    assert status == "live_ahead"
    assert totals.compare(points, saved, [saved, live])[1] == "unstable"
    proof = totals.binding(capture, digest, rows, status, pair)
    assert history.checked_history(capture, files, pair, seal(proof)) == proof
    original_image, app, *_ = merged(files)
    patch = paired.copies.edits(app, rows)
    changed = {k for k, (before, after) in patch.items() if before != after}
    assert changed == {(168 << 22 | 974, 33)}
    image = paired.copies.carry(original_image, rows)
    assert MoiIdentity(image).data == MoiIdentity(paired.copies.rebuild(app, patch)).data
    assert files[12][-5:] == slot(0)
    for key in points:
        for field in totals.FIELDS:
            if key == totals.OCCUPANCY and field == "seconds":
                continue
            mismatched = deepcopy(live)
            mismatched[key][field] += 1
            assert totals.compare(points, saved, [mismatched] * 2)[1] == "diverged"
            with pytest.raises(ValueError, match="changed"):
                history.checked_history(capture, files, [mismatched] * 2, seal(proof))
    changed = deepcopy(live)
    changed[totals.OCCUPANCY]["seconds"] += 1
    with pytest.raises(ValueError, match="changed"):
        history.checked_history(capture, files, [changed] * 2, seal(proof))
    for count in (saved, live):
        count[totals.OCCUPANCY]["changes"] = 0
    assert totals.compare(points, saved, [live] * 2)[1] == "diverged"


def test_other_binary_value_is_not_temporary_occupancy():
    files, capture, _, _ = original(name="Other contact")
    with pytest.raises(ValueError, match="occupancy"):
        totals.retained(files, capture["identity"], include_occupancy=True)


@pytest.mark.parametrize(
    "case", ["released", "inactive", "higher", "active", "wrong_type", "short"]
)
def test_inactive_temporary_ownership(case):
    from bms_tool.native_parallel_totals import inactive_owner

    slots = [PriorityValue(null=()) for _ in range(16)]
    if case == "released":
        assert inactive_owner(slots) == {}
        return
    if case == "short":
        slots.pop()
    elif case == "higher":
        slots[8] = PriorityValue(enumerated=0)
    elif case == "wrong_type":
        slots[15] = PriorityValue(unsigned=0)
    else:
        slots[15] = PriorityValue(enumerated=int(case == "active"))
    if case == "inactive":
        assert inactive_owner(slots) == {"inactive_priority_16": {"type": "enumerated", "value": 0}}
    else:
        with pytest.raises(ValueError, match="priority"):
            inactive_owner(slots)


@pytest.mark.asyncio
async def test_owner_must_be_stable_between_counter_reads(monkeypatch):
    from bms_tool import native_parallel_totals as totals

    owners = iter([{}, {"inactive_priority_16": {"type": "enumerated", "value": 0}}])

    async def owner(*args):
        return next(owners)

    class Peer:
        async def input_atomic(self, *args):
            return 1

    monkeypatch.setattr(totals, "read_station", owner)
    with pytest.raises(ValueError, match="ownership changed"):
        await totals.sample_pair(Peer(), None, {}, {totals.OCCUPANCY: "binary-value,974"})


async def test_matched_six_counters_are_bound_without_editing_them(native_link, monkeypatch):
    peer, _, _, native, _ = native_link
    req, plan, expected, _ = await exercise(native_link, monkeypatch, combined=True, unchanged=True)
    original = dict(peer.files)
    proof = plan["compilation"]["fan_history"]
    assert proof["profile"] == history.UNCHANGED
    assert history.unchanged(proof["measurement"])
    assert proof["original_sha256"] == proof["recovery_sha256"]
    assert proof["result_sha256"] == proof["unadjusted_sha256"] == sha(expected)
    assert not any(e == ("state", "start-restore") for e in peer.events)
    installed = await group.install(native, plan, True)
    assert installed["result"]["status"] == "verified", installed["result"]
    assert installed["result"]["fan_history_readback"]["matched"]
    assert group.grouped.reconstruct(native, installed["intent"]) == expected == peer.files[3]
    recovery = merged(original)[0]
    peer.decode_image(recovery)
    plan2 = await paired.return_plan(native, req, installed)
    assert plan2["payload_sha256"] == sha(recovery)
    returned = await paired.apply_return(native, plan2)
    assert returned["result"]["status"] == "verified", returned["result"]
    assert returned["result"]["fan_history_readback"]["matched"]
    assert native.storage.load(req.capture_id)[1] == original
    assert peer.files[3] == recovery
