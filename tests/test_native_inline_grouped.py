"""Exercise two distinct diagnostic applications, return, and a separate output-free trial."""

import gc
import struct
from copy import deepcopy
from types import MethodType, SimpleNamespace

import pytest
from bacpypes3.apdu import ReadPropertyACK, ReadPropertyMultipleACK
from bacpypes3.basetypes import (
    ErrorType,
    PriorityArray,
    PriorityValue,
    ReadAccessResult,
    ReadAccessResultElement,
    ReadAccessResultElementChoice,
)
from bacpypes3.constructeddata import Any
from bacpypes3.primitivedata import Boolean, CharacterString, Real
from bms_tool import native_inline_draft as draft
from bms_tool import native_inline_grouped as grouped
from bms_tool import native_inline_monitor_transfer as monitor
from bms_tool import native_inline_sampling_proof as proof
from bms_tool import native_snapshot_restore as restore
from bms_tool import native_window_observation as check
from bms_tool.moi_identity import MoiIdentity
from bms_tool.mstp import header_crc
from bms_tool.native_inline_monitor import compile_monitor
from bms_tool.native_inputs import archive, encoded, replace_properties

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_activity_drawing import drawing_source
from .test_native_inline_monitor import observation_peer
from .test_native_inline_register import station
from .test_native_window_evidence import timed_peer
from .test_native_window_observation import collect_before_restore, install_budget_peer

FIRST = 20200


def joined(model="FX-PCV1630-0"):
    base = drawing_source(model)
    original = MoiIdentity(base[3])
    library = MoiIdentity(station(model, wide=True)[3])
    rows = [
        replace_properties(
            original, r, {3807: encoded(Boolean(True)), 2567: encoded(Boolean(True))}
        )
        if original.reader.scalar(r, 2390) == "HTG-EN"
        else original.data[r["offset"] : r["end_offset"]]
        for r in original.records
    ]
    rows += [
        library.data[r["offset"] : r["end_offset"]]
        for r in library.records
        if str(library.reader.scalar(r, 32527)).startswith("controller/library_")
    ]
    return {**base, 3: archive(original, rows)}


def serve_inputs(peer):
    direct = peer.do_ReadPropertyRequest
    names = {"binary-value,21": "HTG-EN", "analog-value,22": "ZNT-SP"}

    async def inputs(self, request):
        obj, pid = str(request.objectIdentifier), int(request.propertyIdentifier)
        settings = getattr(self, "grouped_settings", {})
        if obj not in names and obj not in settings or pid not in (77, 87):
            return await direct(request)
        slots = [PriorityValue(null=()) for _ in range(16)]
        if getattr(self, "changed_priority", False):
            slots[9] = PriorityValue(real=63)
        value = CharacterString({**names, **settings}[obj]) if pid == 77 else PriorityArray(slots)
        await self.response(
            ReadPropertyACK(
                context=request,
                objectIdentifier=request.objectIdentifier,
                propertyIdentifier=request.propertyIdentifier,
                propertyValue=Any(value),
            )
        )

    peer.do_ReadPropertyRequest = MethodType(inputs, peer)


async def absent(self, request):
    results = []
    for access in request.listOfReadAccessSpecs:
        assert [int(p.propertyIdentifier) for p in access.listOfPropertyReferences] == [75]
        if hasattr(self, "expected_fan_identifiers"):
            assert str(access.objectIdentifier) in self.expected_fan_identifiers
        else:
            assert FIRST <= int(access.objectIdentifier[1]) < FIRST + 1200
        self.clearance_reads.append(access.objectIdentifier)
        value = ReadAccessResultElement(
            propertyIdentifier=75,
            readResult=ReadAccessResultElementChoice(
                propertyAccessError=ErrorType(errorClass="object", errorCode="unknown-object")
            ),
        )
        results.append(
            ReadAccessResult(objectIdentifier=access.objectIdentifier, listOfResults=[value])
        )
    await self.response(ReadPropertyMultipleACK(context=request, listOfReadAccessResults=results))


async def original(service, peer, target, mode, source, image):
    peer.decode_image(image)
    plan = await service.preview_snapshot_restore(
        **target,
        operation_id="review-original-" + mode,
        restore_capture_id=source["capture_id"],
        restore_snapshot_sha256=source["snapshot_sha256"],
    )
    returned = await service.apply_snapshot_restore(
        operation_id="return-original-" + mode,
        token=plan["token"],
        review_sha256=plan["review_sha256"],
        historical_application_confirmed=True,
        application_transfer_confirmed=True,
    )
    assert returned["result"]["status"] == "verified", returned["result"]
    assert peer.files[3] == image
    return returned


async def capture(service, target, mode):
    cap = await service.capture(**target, operation_id="take-backup-" + mode)
    return {
        "capture_id": cap["id"],
        "snapshot_sha256": cap["snapshot_evidence_sha256"],
    }


async def trial(
    service,
    peer,
    target,
    mode,
    monkeypatch,
    *,
    method="registers",
    centered=False,
    parallel_fan=False,
):
    source = await capture(service, target, mode)
    baseline = restore.merged(peer.files)[0]
    image, graph = compile_monitor(
        peer.files, FIRST, window_probe=mode, compact_window=True, parallel_fan=parallel_fan
    )
    peer.decode_image(image)
    options = monitor.ClockMonitorReview(
        **target,
        **source,
        first_instance=FIRST,
        window_probe=mode,
        compact_window=True,
        operation_id="review-trial-" + mode,
        parallel_fan=parallel_fan,
    )
    plan = await monitor.review(service, options)
    result = await service.apply_reviewed(
        monitor.MonitorApply(
            operation_id="apply-trial-" + mode,
            token=plan["token"],
            review_sha256=plan["review_sha256"],
            monitor_confirmed=True,
            application_transfer_confirmed=True,
        ),
        default_edit=False,
        inline_kind=monitor.KIND,
    )
    assert result["result"]["status"] == "verified", result["result"]
    assert image == peer.files[3]
    rid = result["intent"]["id"]
    with monkeypatch.context() as local:
        timed_peer(
            peer,
            check.selection(graph),
            local,
            mode=mode,
            registers=graph["window_probe"]["samples"],
        )
        gc.collect()
        evidence = await check.observe(
            service, check.ObserveWindow(**target, operation_id="observe-" + mode, receipt_id=rid)
        )
        assert evidence["comparison"]["status"] == "matched", evidence["comparison"]
        extended = await check.observe(
            service,
            check.ObserveWindow(
                **target,
                operation_id="registers-" + mode,
                receipt_id=rid,
                method=method,
                centered_registers=centered,
            ),
        )
        assert extended["comparison"]["status"] == "matched", extended["comparison"]
        assert ("clock_alignment" in extended) is (method in ("aligned", "controller-time"))
        assert ("controller_time" in extended) is (method == "controller-time")
        assert ("register_layout" in extended.get("controller_time", {})) is centered
        assert extended["comparison"]["register_positions"] == 30
        assert extended["comparison"]["cross_checks"] >= 30
        assert extended["read_only"] and extended["authorizes_transfer"] is False
        assert peer.files[3] == image
    await original(service, peer, target, mode, source, baseline)
    return rid


async def installed(
    native_link,
    monkeypatch,
    *,
    method="registers",
    centered=False,
    sampling="completed-second",
    seed=None,
):
    peer, _, _, service, target = native_link
    observation_peer(peer, "", first_instance=FIRST, allocated_count=1200)
    serve_inputs(peer)
    install_budget_peer(peer)
    peer.budget[863] = 210000
    peer.files = joined() if seed is None else deepcopy(seed)
    collect_before_restore(service, monkeypatch)
    clock = await trial(
        service, peer, target, "clock-30", monkeypatch, method=method, centered=centered
    )
    flow = await trial(
        service, peer, target, "airflow-30", monkeypatch, method=method, centered=centered
    )
    baseline = restore.merged(peer.files)[0]
    source = await capture(service, target, "grouped")
    options = draft.RetainedDraft(
        **target,
        **source,
        first_instance=FIRST,
        operation_id="review-local-grouped-program",
        prototype_source="built-in",
        layout="ordered-activities",
        sampling=sampling,
        purpose="observe",
        include_identifier_counts=True,
    )
    expected, report = draft.from_captures(service, options)
    peer.decode_image(expected)
    command = grouped.GroupedReview(
        **target,
        **source,
        sampling=sampling,
        first_instance=FIRST,
        operation_id="review-grouped-observation",
        draft_review_sha256=report["review_sha256"],
        clock_receipt=clock,
        flow_receipt=flow,
    )
    mark = len(peer.events)
    with pytest.raises(ValueError, match="most recent"):
        await grouped.review(service, command.model_copy(update={"flow_receipt": clock}))
    with pytest.raises(ValueError, match="reviewed local draft"):
        await grouped.review(service, command.model_copy(update={"draft_review_sha256": "0" * 64}))
    monkeypatch.setattr(peer, "do_ReadPropertyMultipleRequest", MethodType(absent, peer))
    peer.changed_priority = True
    with pytest.raises(ValueError, match="clear active network input commands"):
        await grouped.review(service, command)
    peer.changed_priority = False
    previous = len(peer.clearance_reads)
    plan = await grouped.review(service, command)
    assert plan["can_apply"] and not plan["compilation"]["controls_outputs"]
    added = report["compilation"]["added_records"]
    assert len(peer.clearance_reads) == previous + added
    assert plan["live_review"]["confirmed_absent"] == added
    assert ("state", "start-restore") not in peer.events[mark:]
    req = grouped.GroupedApply(
        operation_id="transfer-observation-drawing",
        token=plan["token"],
        review_sha256=plan["review_sha256"],
        application_transfer_confirmed=True,
        grouped_observation_confirmed=True,
    )
    result = await service.apply_reviewed(req, default_edit=False, inline_kind=grouped.KIND)
    assert result["result"]["status"] == "verified", result["result"]
    assert peer.files[3] == expected
    assert result["result"]["preservation"]["existing_control_connections_preserved"]
    assert not result["result"]["preservation"]["runtime_sampling_verified"]
    assert not result["pending"]
    assert len(peer.clearance_reads) == previous + added * 2
    assert grouped.reconstruct(service, result["intent"]) == expected
    intent = result["intent"]
    fields = intent["grouped_request"]
    if sampling in ("guarded-second", "alternating-pulses"):
        assert fields["sampling"] == sampling
        altered = {k: v for k, v in fields.items() if k != "sampling"}
        with pytest.raises(ValueError, match="differs"):
            grouped.reconstruct(service, {**intent, "grouped_request": altered})
    else:
        assert "sampling" not in fields
    with pytest.raises(ValueError, match="differs"):
        grouped.reconstruct(service, {**result["intent"], "payload_sha256": "0" * 64})
    return result, source, baseline


@pytest.mark.parametrize(
    "method,centered",
    [
        ("registers", False),
        ("aligned", False),
        ("controller-time", False),
        ("controller-time", True),
    ],
)
async def test_grouped_transfer_requires_both_actual_traces_and_preserves_all_controls(
    native_link, monkeypatch, method, centered
):
    from .test_native_inline_grouped_readback import check_receipt

    peer, _, _, service, target = native_link
    phase = ""
    observed = []
    read = service.path._read
    record = service.phase

    def note(name, *args, **kwargs):
        nonlocal phase
        phase = name
        return record(name, *args, **kwargs)

    async def checked_read(session, obj, prop, *args, **kwargs):
        scope = session.get("slow_identity_properties", ())
        if prop == "last-restore-time" and phase.startswith(("verify-monitor-", "verify-grouped-")):
            observed.append((phase, (obj, prop) in scope))
        if prop == "max-apdu-length-accepted" and phase == "compare-running-file":
            assert not scope
        return await read(session, obj, prop, *args, **kwargs)

    monkeypatch.setattr(service, "phase", note)
    monkeypatch.setattr(service.path, "_read", checked_read)
    result, source, baseline = await installed(
        native_link, monkeypatch, method=method, centered=centered
    )

    await check_receipt(
        peer, service, target, monkeypatch, result, method=method, centered=centered
    )
    extended = method == "controller-time"
    for side in ("before", "after"):
        assert (f"verify-monitor-{side}-sampling", False) in observed
        assert (f"verify-monitor-{side}-sampling", extended) in observed
        assert (f"verify-grouped-{side}-sampling", extended) in observed
    await original(service, peer, target, "grouped", source, baseline)


async def test_review_new_timing_after_verifying_the_exact_grouped_return(native_link, monkeypatch):
    await review_after_return(native_link, monkeypatch, "guarded-second")


async def test_review_alternating_pulses_after_an_exact_return(native_link, monkeypatch):
    await review_after_return(native_link, monkeypatch, "alternating-pulses")


async def test_newly_saved_offset_only_after_verified_return(native_link, monkeypatch):
    await review_after_return(native_link, monkeypatch, "alternating-pulses", save_offset=True)


async def review_after_return(native_link, monkeypatch, sampling, *, save_offset=False):
    peer, _, _, service, target = native_link
    seed = saved_offset_pair()[0] if save_offset else None
    trial_result, source, baseline = await installed(native_link, monkeypatch, seed=seed)
    observed = trial_result["intent"]
    returned = await original(service, peer, target, "grouped", source, baseline)
    undo = returned["intent"]
    if save_offset:
        peer.files = append_real(peer.files, 3506, -0.125, 0x6F)
        baseline = restore.merged(peer.files)[0]
    fresh = await capture(service, target, "revised")
    old = observed["grouped_request"]
    local = draft.RetainedDraft(
        **target,
        **fresh,
        first_instance=FIRST,
        operation_id="revised-local",
        prototype_source="built-in",
        layout="ordered-activities",
        sampling=sampling,
        purpose="observe",
        include_identifier_counts=True,
    )
    expected, review = draft.from_captures(service, local)
    peer.decode_image(expected)
    request = grouped.GroupedReview(
        **target,
        **fresh,
        first_instance=FIRST,
        operation_id="revised-grouped",
        sampling=sampling,
        draft_review_sha256=review["review_sha256"],
        clock_receipt=old["clock_receipt"],
        flow_receipt=old["flow_receipt"],
        prior_observation_receipt=observed["id"],
        prior_return_receipt=undo["id"],
    )
    changes = [
        {"prior_observation_receipt": None, "prior_return_receipt": None},
        {"prior_observation_receipt": None},
        {"prior_return_receipt": None},
        {"prior_observation_receipt": undo["id"]},
        {"prior_return_receipt": observed["id"]},
        {"flow_receipt": old["clock_receipt"]},
        {"sampling": "completed-second"},
    ]
    mark = len(peer.events)
    for change in changes:
        with pytest.raises(ValueError, match="most recent|prior observation"):
            proof.history(
                service, request.model_copy(update=change), observed["identity"], peer.files
            )
    with pytest.raises(ValueError, match="prior observation"):
        proof.history(service, request.model_copy(update=source), observed["identity"], peer.files)
    history_rows = service.storage.receipts(include_events=False)
    assert len(history_rows) == 6
    for index, part, changed, expected_error in (
        (0, "intent", {"connector_config": {}}, "prior observation"),
        (1, "intent", {"target": {"address": "different-station"}}, "verification"),
        (1, "intent", {"change_kind": "application-restore"}, "verification"),
        (0, "result", {"operational": False}, "verification"),
        (0, "result", {"preservation": {}}, "independent readback"),
        (1, "result", {"preservation": {}}, "independent readback"),
        (1, "result", {"observed_at": "2000-01-01T00:00:00+00:00"}, "prior observation"),
    ):
        rows = deepcopy(history_rows)
        rows[index][part].update(changed)
        with monkeypatch.context() as local:
            local.setattr(service.storage, "receipts", lambda rows=rows, **kw: rows)
            with pytest.raises(ValueError, match=expected_error):
                proof.history(service, request, observed["identity"], peer.files)
    plan = await grouped.review(service, request)
    history = plan["compilation"]["sampling_proof"]
    assert history["recovered_observation"]["monitor_receipt"] == observed["id"]
    assert history["recovered_observation"]["recovery_receipt"] == undo["id"]
    if save_offset:
        assert history["recovered_observation"]["saved_flow_offset"]["current"] == -0.125
        with pytest.raises(ValueError, match="configuration changed"):
            restore.fresh_current(peer.files, append_real(peer.files, 3656, 999.0, 0x6F))
    else:
        assert "saved_flow_offset" not in history["recovered_observation"]
    assert proof.recovery_matches(SimpleNamespace(), observed["compilation"]["sampling_proof"])
    assert not proof.recovery_matches(SimpleNamespace(), history)
    assert not proof.recovery_matches(request, observed["compilation"]["sampling_proof"])
    assert not plan["compilation"]["controls_outputs"]
    with pytest.raises(ValueError, match="verification"):
        with monkeypatch.context() as local:
            rows = deepcopy(history_rows)
            rows[0]["pending"] = True
            local.setattr(service.storage, "receipts", lambda **kw: rows)
            grouped.fresh_compile(service, plan, peer.files)
    assert ("state", "start-restore") not in peer.events[mark:]
    options = grouped.GroupedApply(
        operation_id="transfer-revised-timing",
        token=plan["token"],
        review_sha256=plan["review_sha256"],
        application_transfer_confirmed=True,
        grouped_observation_confirmed=True,
    )
    applied = await service.apply_reviewed(options, default_edit=False, inline_kind=grouped.KIND)
    assert applied["result"]["status"] == "verified"
    assert not applied["pending"] and peer.files[3] == expected
    assert grouped.reconstruct(service, applied["intent"]) == expected
    assert applied["result"]["preservation"]["existing_control_connections_preserved"]
    assert not applied["result"]["preservation"]["runtime_sampling_verified"]
    await original(service, peer, target, "revised", fresh, baseline)


@pytest.mark.parametrize("model", ["MS-VMA1630-0", "FX-PCV1630-0"])
@pytest.mark.parametrize("firmware", ["6.2.2.6", "6.2.0.1054"])
def test_output_independent_layout_on_both_releases(model, firmware):
    check_output_independent_layout(model, firmware, "completed-second")


@pytest.mark.parametrize("model", ["MS-VMA1630-0", "FX-PCV1630-0"])
@pytest.mark.parametrize("firmware", ["6.2.2.6", "6.2.0.1054"])
def test_guarded_layout_on_both_releases(model, firmware):
    check_output_independent_layout(model, firmware, "guarded-second")


@pytest.mark.parametrize("model", ["MS-VMA1630-0", "FX-PCV1630-0"])
@pytest.mark.parametrize("firmware", ["6.2.2.6", "6.2.0.1054"])
def test_alternating_pulses_on_both_releases(model, firmware):
    check_output_independent_layout(model, firmware, "alternating-pulses")


def check_output_independent_layout(model, firmware, sampling):
    files = joined(model)
    app = restore.merged(files)[1]
    options = SimpleNamespace(
        sampling=sampling,
        first_instance=FIRST,
        flow_receipt="f" * 32,
        clock_receipt="c" * 32,
        draft_review_sha256="a" * 64,
    )
    trials = {
        "original_shape": proof.application_shape(app),
        "clock": {"monitor_receipt": options.clock_receipt},
        "airflow": {"monitor_receipt": options.flow_receipt},
    }
    identity = {
        "device": f"device,{app.instance}",
        "vendor-identifier": 5,
        "model-name": model,
        "firmware-revision": firmware,
    }
    image, graph = grouped.compile_grouped(identity, files, options, trials)
    assert graph["activity_layout"]["record_order"] == "parent-first"
    assert graph["shadow"] and not graph["controls_outputs"]
    assert not graph["old_wires_replaced"] and not graph["field_execution_verified"]
    assert graph["identifier_counts"]["added"] == graph["added_records"]
    assert len(MoiIdentity(image).records) == len(app.records) + graph["added_records"]
    with pytest.raises(ValueError, match="No matching"):
        grouped.compile_grouped(
            {**identity, "firmware-revision": "unknown"}, files, options, trials
        )


def saved_offset_pair(pid=3506, *, value=-0.125, storage=0x6F, include=True):
    files = joined()
    app = MoiIdentity(files[3])
    rows = [
        replace_properties(app, r, {3506: encoded(Real(0.25))})
        if include and r["class_id"] == 570
        else app.data[r["offset"] : r["end_offset"]]
        for r in app.records
    ]
    original = {**files, 3: archive(app, rows)}
    return original, append_real(original, pid, value, storage)


def append_real(files, pid, value, storage):
    oid = (570 << 22) | 12
    data = struct.pack(">f", value)
    entry = struct.pack(">HIHBBHHH", 16, oid, pid, storage, 4, 570, len(files[12]), 77)
    return {
        **files,
        11: files[11] + entry,
        12: files[12] + data + bytes([header_crc(data) ^ 255]),
    }


def test_saved_offset_history_preserves_current_review_and_checked_saved_value():
    historical, current = saved_offset_pair()
    original = deepcopy((historical, current))
    assert proof.returned_configuration(historical, current) == {
        "class": 570,
        "instance": 12,
        "property": 3506,
        "previous": 0.25,
        "current": -0.125,
    }
    assert proof.returned_configuration(current, current) is None
    assert (historical, current) == original
    with pytest.raises(ValueError, match="configuration changed"):
        restore.fresh_current(historical, current)
    with pytest.raises(ValueError, match="configuration changed"):
        restore.fresh_current(current, saved_offset_pair(value=0.25)[1])


@pytest.mark.parametrize(
    "fault",
    [
        "factor",
        "absent",
        "directory",
        "extra",
        "alias",
        "class",
        "value",
        "crc",
        "program",
        "storage",
    ],
)
def test_saved_offset_history_rejects_unverified_changes(fault):
    old, new = saved_offset_pair(
        3656 if fault == "factor" else 3506,
        include=fault != "absent",
        storage=0xEF if fault == "storage" else 0x6F,
        value=float("nan") if fault == "value" else -0.125,
    )
    if fault == "directory":
        new[11] = bytes([new[11][0] ^ 1]) + new[11][1:]
    elif fault == "extra":
        new[12] += b"\x00"
    elif fault == "crc":
        new[12] = new[12][:-1] + bytes([new[12][-1] ^ 1])
    elif fault == "program":
        new[3] = joined()[3]
    elif fault in ("alias", "class"):
        pos = -14 if fault == "alias" else -6
        new[11] = new[11][:pos] + bytes([new[11][pos] ^ 1]) + new[11][pos + 1 :]
    with pytest.raises(ValueError):
        proof.returned_configuration(old, new)


def test_original_identity_ignores_only_the_calculated_offset_in_prior_history():
    initial = MoiIdentity(joined()[3])

    def updated(offset, factor):
        rows = [
            replace_properties(
                initial, record, {3506: encoded(Real(offset)), 3656: encoded(Real(factor))}
            )
            if record["class_id"] == 570
            else initial.data[record["offset"] : record["end_offset"]]
            for record in initial.records
        ]
        return proof.application_shape(MoiIdentity(archive(initial, rows)))

    shape = updated(0.00001, 400.0)
    assert shape == updated(-0.0002, 400.0)
    assert shape != updated(0.00001, 405.0)
    assert shape != proof.application_shape(initial)


@pytest.mark.parametrize("fault", ["allocator", "allocation", "memory", "underreported"])
async def test_live_allocation_and_memory_limits(fault):
    props = {787: 50, 1292: 1200, 1291: 3000, 863: 200000}

    async def read(session, device, pid, datatype):
        return props[pid]

    graph = {
        "added_objects": ["analog-value,51", "binary-value,52"],
        "original_record_count": 1200,
        "expanded_increase": 143000,
    }

    async def evaluate():
        return await grouped.budget(
            SimpleNamespace(input_atomic=read), None, {"device": "device,41"}, graph
        )

    assert (await evaluate())["projected"] == 1202
    props.update(
        {
            "allocator": {787: 52},
            "allocation": {1292: 2549},
            "memory": {863: 143000},
            "underreported": {1292: 980},
        }[fault]
    )
    with pytest.raises(ValueError, match="allocator|memory budget"):
        await evaluate()
