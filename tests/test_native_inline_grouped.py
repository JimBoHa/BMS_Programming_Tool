"""Exercise two distinct diagnostic applications, return, and a separate output-free trial."""

import gc
import time
from copy import deepcopy
from datetime import datetime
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
from bms_tool import native_applications as applications
from bms_tool import native_inline_draft as draft
from bms_tool import native_inline_grouped as grouped
from bms_tool import native_inline_monitor_transfer as monitor
from bms_tool import native_inline_sampling_proof as proof
from bms_tool import native_snapshot_restore as restore
from bms_tool import native_window_observation as check
from bms_tool.moi_identity import MoiIdentity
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
    early_taper=False,
    low_gain=False,
    extended=False,
):
    peer, _, _, service, target = native_link
    observation_peer(peer, "", first_instance=FIRST, allocated_count=1200)
    serve_inputs(peer)
    install_budget_peer(peer)
    peer.budget[863] = 210000
    peer.files = joined()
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
        early_taper=early_taper,
        low_gain=low_gain,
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
        early_taper=early_taper,
        low_gain=low_gain,
        extended_preflight=extended,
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
    if extended:
        expires = datetime.fromisoformat(plan["expires_at"])
        end = datetime.fromisoformat(plan["preflight_expires_at"])
        assert (end - expires).total_seconds() == 600
        assert (
            expires - datetime.fromisoformat(plan["created_at"])
        ).total_seconds() == pytest.approx(900, abs=1)
        assert plan["grouped_request"]["extended_preflight"]
        check = grouped.guard_network_commands

        async def slow_check(*args, **kwargs):
            result = await check(*args, **kwargs)
            # Only this service sees an extra 901 seconds, after approval and the
            # real repeat input and allocation checks. Never change the process clock.
            monkeypatch.setattr(
                applications, "time", SimpleNamespace(monotonic=lambda: time.monotonic() + 901)
            )
            return result

        monkeypatch.setattr(grouped, "guard_network_commands", slow_check)
    else:
        assert (
            "preflight_expires_at" not in plan
            and "extended_preflight" not in plan["grouped_request"]
        )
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
    if early_taper or low_gain:
        option = "low_gain" if low_gain else "early_taper"
        assert fields[option]
        assert ("low_gain" in fields) == low_gain
        assert ("early_taper" in fields) == early_taper
        old = {k: v for k, v in fields.items() if k != option}
        with pytest.raises(ValueError, match="saved response"):
            grouped.reconstruct(service, {**intent, "grouped_request": old})
    else:
        assert "early_taper" not in fields and "low_gain" not in fields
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


async def test_large_observation_can_finish_a_slow_preflight(native_link, monkeypatch):
    result, _, _ = await installed(
        native_link, monkeypatch, sampling="alternating-pulses", extended=True
    )
    assert result["intent"]["grouped_request"]["extended_preflight"] is True
    assert result["result"]["preservation"]["controls_outputs"] is False


def deadline_plan(extended):
    options = grouped.GroupedReview.model_construct(extended_preflight=extended)
    graph = {
        "controls_outputs": False,
        "shadow": True,
        "old_wires_replaced": 0,
        "added_records": 1159,
    }
    expires = "2025-11-10T12:15:00+00:00"
    body = {
        "operation_profile": grouped.PROFILE,
        "change_kind": grouped.KIND,
        "can_apply": True,
        "expires_at": expires,
        "compilation": graph,
        **grouped.receipt_fields(options),
        **grouped.preflight_window(options, graph, expires),
    }
    return {"body": body, "options": options, "expires": 900.0, "digest": grouped.seal(body)}


@pytest.mark.parametrize("extended", [True, False])
def test_submission_expiry_is_independent_of_preflight(extended):
    plan = deadline_plan(extended)
    assert grouped.dispatch_deadline(plan) == (1500 if extended else 900)
    assert plan["expires"] == 900 and plan["body"]["expires_at"] == "2025-11-10T12:15:00+00:00"
    if extended:
        assert plan["body"]["preflight_expires_at"] == "2025-11-10T12:25:00+00:00"
    else:
        assert "preflight_expires_at" not in plan["body"]
        assert "extended_preflight" not in plan["body"]["grouped_request"]


@pytest.mark.parametrize(
    "change",
    [
        {"controls_outputs": True},
        {"shadow": False},
        {"old_wires_replaced": 1},
        {"added_records": 999},
    ],
)
def test_reject_extension_on_other_graphs(change):
    plan = deadline_plan(True)
    plan["body"]["compilation"].update(change)
    plan["digest"] = grouped.seal(plan["body"])
    with pytest.raises(ValueError, match="large output-independent"):
        grouped.dispatch_deadline(plan)


@pytest.mark.parametrize("extended", [True, False])
def test_no_caller_selected_deadline(extended):
    plan = deadline_plan(extended)
    plan["body"]["preflight_expires_at"] = "2025-11-10T12:45:00+00:00"
    with pytest.raises(ValueError, match="inconsistent"):
        grouped.dispatch_deadline(plan)
    plan["digest"] = grouped.seal(plan["body"])
    with pytest.raises(ValueError, match="inconsistent"):
        grouped.dispatch_deadline(plan)


def test_cannot_optionally_upgrade_an_existing_review():
    plan = deadline_plan(False)
    plan["options"] = plan["options"].model_copy(update={"extended_preflight": True})
    with pytest.raises(ValueError, match="inconsistent"):
        grouped.dispatch_deadline(plan)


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


async def review_after_return(native_link, monkeypatch, sampling):
    peer, _, _, service, target = native_link
    trial_result, source, baseline = await installed(native_link, monkeypatch)
    observed = trial_result["intent"]
    returned = await original(service, peer, target, "grouped", source, baseline)
    undo = returned["intent"]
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
    # A full collection inside the simulated controller's allocation reply
    # blocked the shared event loop for 115 ms. Collect discarded drawings
    # before the real preflight, keeping every exchange and its 100 ms deadline.
    guard = grouped.guard

    async def before_allocation(*args, **kwargs):
        gc.collect()
        return await guard(*args, **kwargs)

    with monkeypatch.context() as local:
        local.setattr(grouped, "guard", before_allocation)
        applied = await service.apply_reviewed(
            options, default_edit=False, inline_kind=grouped.KIND
        )
    assert applied["result"]["status"] == "verified", applied["result"]["errors"]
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


async def test_grouped_observation_reports_recovery_across_both_file_comparisons(
    native_link, monkeypatch
):
    from .test_native_inline_grouped_readback import check_receipt

    peer, _, _, service, target = native_link
    result, _, _ = await installed(
        native_link, monkeypatch, method="controller-time", centered=True
    )
    await check_receipt(
        peer,
        service,
        target,
        monkeypatch,
        result,
        method="controller-time",
        centered=True,
        extra_reads=3,
    )
