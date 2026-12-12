"""Execute the serialized diagnostic and exercise transfer and recovery on an authored peer."""

import gc
from collections import deque
from types import MethodType, SimpleNamespace

import pytest
from bacpypes3.apdu import ReadPropertyACK
from bacpypes3.basetypes import PriorityValue
from bacpypes3.constructeddata import Any
from bacpypes3.primitivedata import Unsigned
from bms_tool.moi_identity import MoiIdentity, seal
from bms_tool.moi_parameters import ParameterApplication
from bms_tool.native_inline_monitor import compile_monitor
from bms_tool.native_inline_monitor_transfer import (
    ClockMonitorReview,
    MonitorApply,
    guard_network_commands,
    review,
    validate_review,
)
from bms_tool.native_inline_window import check_capacity
from pydantic import ValidationError

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_monitor import fixture, observation_peer
from .test_native_inline_register import station


class Diagram:
    """Small independent evaluator. Only the serialized records determine the calculation."""

    def __init__(self, binary, report):
        app = MoiIdentity(binary)
        read = app.reader.scalar
        graph = app.reader.diagram(report["root"], retained_activity_refs=True)
        refs = {b["ref"]: b["index"] for b in graph["blocks"]}
        start = len(refs) - report["new_blocks"]
        self.order = [i for i in graph["execution_order"] if i >= start + 6]
        self.types, self.defaults, self.oids, self.inputs = {}, {}, {}, {}
        self.timer = (start + 5, 1081)
        self.airflow = None
        probe = report["window_probe"]
        if "airflow_source" in probe:
            src = probe["airflow_source"]
            self.airflow = refs[src["parent"]], src["port"]
        for record in app.records:
            ref = read(record, 32527)
            if ref in refs:
                self.types[refs[ref]] = read(record, 3670), read(record, 518)
            elif ref and ref.rpartition(".")[0] in refs:
                key = refs[ref.rpartition(".")[0]], read(record, 3365)
                self.defaults[key] = read(record, 3113)
                self.oids[read(record, 75)] = key
        for link in graph["connections"][report["original_wires"] :]:
            into = refs[link["target_ref"]], link["target_port"]
            src = refs[link["source_ref"]], link["source_port"]
            assert into[0] >= start and into not in self.inputs
            assert src[0] >= start or src == self.airflow
            self.inputs[into] = src
        self.memory = {}

    def scan(self, second, flow, *, witness_already_current=False):
        for _ in range(6):
            values = {self.timer: second, self.airflow: flow}
            pending = {}
            for idx in self.order:

                def get(pin, i=idx, values=values):
                    key = i, pin
                    if key in self.inputs:
                        return values[self.inputs[key]]
                    return self.defaults[key]

                match self.types[idx]:
                    case (79, None):
                        value = self.memory.get(idx, 0)
                        pending[idx] = self.inputs[idx, 513]
                        if witness_already_current and pending[idx] == self.timer:
                            value = second
                    case (30, 5):
                        assert get(637) == 0
                        value = get(50083) == get(50084)
                    case (32, 3):
                        value = get(50083) >= get(50084)
                    case (14, None):
                        value = get(7001 if get(961) else 7000)
                    case (26, 3):
                        value = bool(get(7000)) != bool(get(7001))
                    case (41, 14):
                        value = get(7000) + get(7001)
                        if (idx, 7002) in self.inputs:
                            value += get(7002)
                    case (43, 13):
                        value = get(7000) - get(7001)
                    case (42, 12):
                        value = get(7000) / get(7001)
                    case other:
                        raise AssertionError(other)
                values[idx, 85] = value
            updated = {k: values[v] for k, v in pending.items()}
            if updated == self.memory:
                return {oid: values[k] for oid, k in self.oids.items() if k in values}
            self.memory = updated
        raise AssertionError("The diagnostic feedback did not settle")


@pytest.mark.parametrize("model", ["FX-PCV1630-0", "MS-VMA1630-0"])
@pytest.mark.parametrize("mode", ["airflow-edge", "clock-30", "airflow-30"])
def test_serialized_window_follows_clock_not_scan_count(mode, model):
    files = station(model)
    out, report = compile_monitor(files, 2020, window_probe=mode)
    assert (out, report) == compile_monitor(files, 2020, window_probe=mode)
    diagram = Diagram(out, report)
    probe = report["window_probe"]
    assert not probe["controls_outputs"]
    assert "sampling_register" not in report
    assert report["new_records"] == len(set(report["added_objects"]))
    assert report["new_records"] == (132 if mode == "airflow-edge" else 642)
    assert probe["revision"] == 2 and probe["source_period"] == "last-completed-second"
    assert probe["resources"]["file_bytes"] == len(out)
    assert probe["resources"]["records"] == len(MoiIdentity(out).records)
    samples = deque(maxlen=30)
    slots = {}
    last_completed = 0
    for i in range(182):
        second = (55 - i) % 60
        flow = (i * 37 % 151) * 1.25
        if i:
            samples.append(last_completed)
            slots[second % 30] = last_completed
        # A repeated execution, even with changed airflow, cannot advance the window.
        for tick, value in [(second, flow), (second or 60, flow + 1000), (second, flow + 1)]:
            observed = diagram.scan(tick, value)
            assert observed[probe["phase"]] == second
            assert observed[probe["sample"]] == pytest.approx(last_completed)
            assert observed[probe["odd"]] == bool(second % 2)
            active = "odd_track" if second % 2 else "even_track"
            assert observed[probe[active]] == (second if mode == "clock-30" else value)
            if mode == "airflow-edge":
                assert "mean" not in probe
                continue
            assert observed[probe["address"]] == second % 30
            if len(samples) == 30:
                assert [observed[k] for k in probe["samples"]] == [slots[j] for j in range(30)]
                assert observed[probe["mean"]] == pytest.approx(sum(samples) / 30)
        last_completed = second if mode == "clock-30" else flow + 1


def test_sampler_does_not_depend_on_a_visible_difference_across_last_value():
    files = station()
    old, old_report = compile_monitor(files, 2020, window_probe="airflow-edge", window_revision=1)
    new, new_report = compile_monitor(files, 2020, window_probe="airflow-edge")
    assert "revision" not in old_report["window_probe"]
    before, after = Diagram(old, old_report), Diagram(new, new_report)
    readings = [10.5, 35.0, 90.0, 68.0, 16.0]
    for i, (phase, flow) in enumerate(zip([2, 1, 60, 59, 58], readings, strict=True)):
        stuck = before.scan(phase, flow, witness_already_current=True)
        result = after.scan(phase, flow, witness_already_current=True)
        assert stuck[old_report["window_probe"]["sample"]] == 0
        assert result[new_report["window_probe"]["sample"]] == (readings[i - 1] if i else 0)


def test_probe_selection_rejects_unsupported_or_ambiguous_programs():
    with pytest.raises(ValueError, match="Choose a window"):
        compile_monitor(station(), 2020, window_probe="airflow-30", sample_register=True)
    with pytest.raises(ValueError, match="Choose a window"):
        compile_monitor(station(), 2020, window_probe=True)
    with pytest.raises(ValueError, match="No released typed source"):
        compile_monitor(fixture(), 2020, window_probe="airflow-edge")
    with pytest.raises(ValidationError):
        ClockMonitorReview(
            operation_id="test-window-probe",
            device="device,123",
            first_instance=2020,
            capture_id="a" * 32,
            snapshot_sha256="b" * 64,
            window_probe="unknown",
        )


async def test_budget_uses_live_allocation_and_includes_pins():
    _, report = compile_monitor(station(), 2020, window_probe="airflow-30")
    actual = {1291: 3000, 1292: 1120, 863: 150000}

    async def atom(session, oid, pid, kind):
        assert oid == "device,123" and kind is Unsigned
        return actual[pid]

    target = {"firmware-revision": "6.2.0.1054", "device": "device,123"}
    node = SimpleNamespace(input_atomic=atom)
    result = await check_capacity(node, None, target, report)
    assert result["projected"] == 1762 and not result["runtime_fit_proven"]
    for key, value in ((1291, 900), (1292, 2090), (1292, 1), (863, 0)):
        saved = actual[key]
        actual[key] = value
        with pytest.raises(ValueError):
            await check_capacity(node, None, target, report)
        actual[key] = saved
    with pytest.raises(ValueError, match="profile"):
        await check_capacity(node, None, {**target, "firmware-revision": "6.2.2.6"}, report)
    report["window_probe"]["resources"]["root_members"] = 201
    with pytest.raises(ValueError, match="envelope"):
        await check_capacity(node, None, target, report)


def install_budget_peer(peer):
    direct = peer.do_ReadPropertyRequest
    peer.budget = {1291: 3000, 1292: 1200, 863: 140000}

    async def reading(self, req):
        pid = int(req.propertyIdentifier)
        if tuple(map(int, req.objectIdentifier)) != (8, self.instance) or pid not in self.budget:
            return await direct(req)
        if pid == 1292 and self.clearance_reads and getattr(self, "allocate_mid_check", False):
            self.budget[pid] += 1
        await self.response(
            ReadPropertyACK(
                context=req,
                objectIdentifier=req.objectIdentifier,
                propertyIdentifier=req.propertyIdentifier,
                propertyValue=Any(Unsigned(self.budget[pid])),
            )
        )

    peer.do_ReadPropertyRequest = MethodType(reading, peer)


def collect_before_restore(service, monkeypatch):
    # The client and the authored controller share one event loop. On a full
    # test run a generation-two collection took 109 ms inside a 100 ms UDP
    # exchange. Reclaim the discarded review graphs before dispatch, keeping
    # all request deadlines, journal writes and wire checks intact.
    record = service.storage.intent

    def after_compilation(body):
        gc.collect()
        return record(body)

    monkeypatch.setattr(service.storage, "intent", after_compilation)


@pytest.mark.parametrize("mode", ["airflow-edge", "clock-30", "airflow-30"])
async def test_udp_window_round_trip_does_not_claim_sampling_from_file_success(
    native_link, mode, monkeypatch
):
    peer, _, _, service, target = native_link
    collect_before_restore(service, monkeypatch)
    observation_peer(peer, "", first_instance=2020, allocated_count=642)
    install_budget_peer(peer)
    files = station()
    original, _ = ParameterApplication(files[3], files[11], files[12]).compile()
    peer.files = files.copy()
    expected, _ = compile_monitor(files, 2020, window_probe=mode)
    for image in (original, expected):
        peer.decode_image(image)
    cap = await service.capture(**target, operation_id="original-window-timing")
    options = ClockMonitorReview(
        **target,
        operation_id="review-window-timing",
        first_instance=2020,
        capture_id=cap["id"],
        snapshot_sha256=cap["snapshot_evidence_sha256"],
        window_probe=mode,
    )
    plan = await review(service, options)
    assert plan["live_review"]["capacity"]["allocated"] == 1200
    assert plan["compilation"]["window_probe"]["mode"] == mode
    body = {k: v for k, v in plan.items() if k not in ("token", "review_sha256")}
    validate_review({"body": body, "digest": seal(body), "options": options})
    for change in ({"window_probe": "off"}, {"scheduled_reissue_object": "multi-state-value,123"}):
        with pytest.raises(ValueError, match="review has changed"):
            validate_review(
                {"body": body, "digest": seal(body), "options": options.model_copy(update=change)}
            )
    req = MonitorApply(
        operation_id="apply-window-timing",
        token=plan["token"],
        review_sha256=plan["review_sha256"],
        monitor_confirmed=True,
        application_transfer_confirmed=True,
    )
    reply = await service.apply_reviewed(req, default_edit=False, inline_kind="inline-monitor")
    assert reply["result"]["status"] == "verified", reply["result"]
    assert reply["result"]["preservation"]["runtime_sampling_verified"] is False
    assert peer.files[3] == expected
    assert peer.decode_image.cache_info().misses == 2
    assert MoiIdentity(peer.files[3]).data == MoiIdentity(expected).data
    plan = await service.preview_snapshot_restore(
        **target,
        operation_id="restore-window-review",
        restore_capture_id=cap["id"],
        restore_snapshot_sha256=cap["snapshot_evidence_sha256"],
    )
    restored = await service.apply_snapshot_restore(
        operation_id="restore-window-graph",
        token=plan["token"],
        review_sha256=plan["review_sha256"],
        historical_application_confirmed=True,
        application_transfer_confirmed=True,
    )
    assert restored["result"]["status"] == "verified", restored["result"]
    assert MoiIdentity(peer.files[3]).data == MoiIdentity(original).data
    assert peer.files[3] == original
    assert peer.decode_image.cache_info().misses == 2


async def test_new_allocation_during_slot_checks_invalidates_review(native_link):
    peer, _, _, service, target = native_link
    observation_peer(peer, "", first_instance=2020, allocated_count=132)
    install_budget_peer(peer)
    peer.allocate_mid_check = True
    peer.files = station()
    cap = await service.capture(**target, operation_id="window-in-flight-source")
    with pytest.raises(ValueError, match="allocation changed"):
        await review(
            service,
            ClockMonitorReview(
                **target,
                operation_id="window-in-flight-review",
                capture_id=cap["id"],
                snapshot_sha256=cap["snapshot_evidence_sha256"],
                first_instance=2020,
                window_probe="airflow-edge",
            ),
        )
    assert ("state", "start-restore") not in peer.events


async def test_late_budget_change_cannot_start_restore(native_link):
    peer, _, _, service, target = native_link
    observation_peer(peer, "", first_instance=2020, allocated_count=132)
    install_budget_peer(peer)
    peer.files = station()
    before = peer.files[3]
    cap = await service.capture(**target, operation_id="window-budget-source")
    plan = await review(
        service,
        ClockMonitorReview(
            **target,
            operation_id="window-budget-review",
            first_instance=2020,
            capture_id=cap["id"],
            snapshot_sha256=cap["snapshot_evidence_sha256"],
            window_probe="airflow-edge",
        ),
    )
    peer.budget[1292] = 2950
    result = await service.apply_reviewed(
        MonitorApply(
            operation_id="window-budget-apply",
            token=plan["token"],
            review_sha256=plan["review_sha256"],
            monitor_confirmed=True,
            application_transfer_confirmed=True,
        ),
        default_edit=False,
        inline_kind="inline-monitor",
    )
    assert not result["result"]["may_have_applied"] and peer.files[3] == before
    assert "budget" in str(result["result"]["errors"])


async def test_only_explicit_same_unoccupied_fallback_can_be_coordinated():
    files = fixture(network_input=True)
    from .test_native_inline_monitor import ROOT

    slots = [PriorityValue(null=()) for _ in range(16)]
    slots[14] = PriorityValue(unsigned=2)
    point = {
        "object-name": "Schedule input",
        "priority-array": slots,
        "out-of-service": False,
        "reliability": 0,
        "relinquish-default": 2,
        "present-value": 2,
        "state-text": ["Occupied", "UnOccupied"],
    }

    async def read(_, oid, key):
        assert oid == "multi-state-value,40"
        return point[key]

    native = SimpleNamespace(path=SimpleNamespace(_read=read))
    target = {"firmware-revision": "6.2.0.1054"}
    options = SimpleNamespace(window_probe="airflow-edge", scheduled_reissue_object=None)
    with pytest.raises(ValueError, match="priority 15"):
        await guard_network_commands(native, None, target, files, ROOT, options)
    options.scheduled_reissue_object = "multi-state-value,40"
    with pytest.raises(ValueError, match="fallback has changed"):
        await guard_network_commands(native, None, target, files, ROOT, options)
    with pytest.raises(ValueError, match="requires"):
        await guard_network_commands(
            native, None, {"firmware-revision": "6.2.2.6"}, files, ROOT, options
        )
    options.scheduled_reissue_object = "multi-state-value,41"
    with pytest.raises(ValueError, match="absent"):
        await guard_network_commands(native, None, target, files, ROOT, options)
    from bms_tool.native_inline_window import check_unoccupied

    name = "OCC-SCHEDULE"
    oid = "multi-state-value,40"
    await check_unoccupied(native, None, oid, name, slots)
    for key, value in (
        ("out-of-service", True),
        ("reliability", 1),
        ("relinquish-default", 4),
        ("present-value", 1),
        ("state-text", ["Unoccupied", "Occupied"]),
    ):
        saved = point[key]
        point[key] = value
        with pytest.raises(ValueError):
            await check_unoccupied(native, None, oid, name, slots)
        point[key] = saved
    slots[7] = PriorityValue(unsigned=2)
    with pytest.raises(ValueError, match="fallback has changed"):
        await check_unoccupied(native, None, oid, name, slots)
