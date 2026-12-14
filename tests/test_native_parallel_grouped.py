"""Grouped proof on discrete parallel terminals with an independently measured current switch."""

import gc
from collections import Counter, defaultdict
from types import SimpleNamespace

import pytest
from bacpypes3.primitivedata import ObjectIdentifier
from bms_tool import native_inline_grouped as group
from bms_tool import native_inline_grouped_readback as read
from bms_tool import native_inline_sampling_proof as proof
from bms_tool.native_parallel_sequence import compile_parallel
from bms_tool.native_snapshot_restore import merged
from bms_tool.property_evidence import PropertyEvidence

from . import test_native_inline_grouped as peer_tools
from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_grouped import FIRST, joined
from .test_native_inline_grouped_readback import check_receipt, control
from .test_native_parallel_observation import prepare
from .test_native_parallel_reheat import sample


def inputs(model="FX-PCV1630-0", release="6.2.0.1054"):
    files = sample(model, source=joined)
    original = merged(files)[1]
    options = SimpleNamespace(
        sampling="alternating-pulses",
        parallel_fan=True,
        first_instance=FIRST,
        flow_receipt="f" * 32,
        clock_receipt="c" * 32,
        draft_review_sha256="a" * 64,
    )
    history = {
        "original_shape": proof.application_shape(original),
        "clock": {"monitor_receipt": options.clock_receipt, "parallel_fan": True},
        "airflow": {"monitor_receipt": options.flow_receipt, "parallel_fan": True},
    }
    identity = {
        "device": f"device,{original.instance}",
        "vendor-identifier": 5,
        "model-name": model,
        "firmware-revision": release,
    }
    return identity, files, options, history


@pytest.mark.parametrize("model", ["MS-VMA1630-0", "FX-PCV1630-0"])
@pytest.mark.parametrize("release", ["6.2.0.1054", "6.2.2.6"])
def test_reopen_parallel_drawing_and_checked_proof_points(model, release):
    identity, files, options, history = inputs(model, release)
    image, graph = group.compile_grouped(identity, files, options, history)
    assert image == compile_parallel(files, FIRST, purpose="observe")[0]
    assert graph["parallel_fan"] is True and not graph["controls_outputs"]
    assert graph["old_wires_replaced"] == 0 and graph["shadow"]
    assert graph["identifier_counts"]["added"] == graph["added_records"]
    selectors = read.selection(image, graph)["control"]
    assert selectors["fan_command"] == [graph["points"]["fan_command"], 85]
    assert selectors["fan_contact"] == [graph["points"]["fan_status"], 85]
    assert selectors["fan_requested"][0] in graph["fan_converters"]
    assert selectors["fan_proven"][0] in graph["fan_converters"]
    assert selectors["fan_proven"] != selectors["fan_requested"]
    assert list(selectors)[-1] == "closing_clock"
    with pytest.raises(ValueError, match="fan"):
        read.selection(image, {**graph, "fan_converters": []})


@pytest.mark.parametrize("change", ["clock", "airflow", "sampling"])
def test_cannot_borrow_clock_or_airflow_receipts_from_other_profiles(change):
    identity, files, options, history = inputs()
    if change == "sampling":
        options.sampling = "completed-second"
    else:
        history[change].pop("parallel_fan")
    with pytest.raises(ValueError, match="parallel fan"):
        group.compile_grouped(identity, files, options, history)


def test_idle_proposal_checks_both_fan_signals_during_every_reply():
    image, graph = group.compile_grouped(*inputs())
    selectors = read.selection(image, graph)["control"]
    names = ["fan_command", "fan_contact", "fan_requested", "fan_proven"]
    rows = [{**r, **dict.fromkeys(names, False)} for r in control()]
    assert read.compare_control(rows, selectors)["status"] == "matched"
    for k in names:
        rows[5][k] = True
        assert read.compare_control(rows, selectors)["errors"] == {"fan_left_idle": 1}
        rows[5][k] = 0
        with pytest.raises(ValueError):
            read.compare_control(rows, selectors)
        rows[5][k] = False
    with pytest.raises(ValueError, match="fan"):
        read.compare_control(
            [{k: v for k, v in r.items() if k != "fan_contact"} for r in rows],
            {k: v for k, v in selectors.items() if k != "fan_contact"},
        )


def check_clearance(expected, received, evidence, *, paired):
    """Verify one full pass. Count retries only for a proven loss on that identifier."""
    packets = Counter(str(ObjectIdentifier(tuple(oid))) for oid in received)
    assert set(packets) == expected
    if not paired:
        assert packets == Counter(expected)
        return
    attempts = defaultdict(list)
    for row in evidence:
        attempts[row["object"]].append(row)
    assert set(attempts) == expected
    for point, rows in attempts.items():
        assert packets[point] == len(rows)
        assert 1 <= len(rows) <= 2
        assert all(r["property_id"] == 75 and r["invoke_id"] is not None for r in rows)
        if len(rows) == 2:
            first, second = rows
            assert first["status"] == "timeout" or (
                first["status"] == "native_error"
                and first["request_diagnostics"].get("local_no_response") is True
            )
            assert first["invoke_id"] != second["invoke_id"]
        reply = rows[-1]
        assert reply["status"] == "native_error" and reply["transport_evidence"]
        assert reply["native_error"]["errorClass"]["value"] == 1
        assert reply["native_error"]["errorCode"]["value"] == 31


@pytest.mark.parametrize("first", ["none", "timeout", "local-no-response"])
def test_clearance_counts_only_an_independently_attributed_retry(first):
    point = "analog-value,8"
    packet = (2, 8)
    reply = {
        "object": point,
        "property_id": 75,
        "status": "native_error",
        "invoke_id": 19,
        "transport_evidence": {"matched": True},
        "native_error": {"errorClass": {"value": 1}, "errorCode": {"value": 31}},
    }
    evidence = [reply]
    if first != "none":
        evidence.insert(
            0,
            {
                "object": point,
                "property_id": 75,
                "invoke_id": 18,
                "status": "timeout" if first == "timeout" else "native_error",
                "request_diagnostics": {"local_no_response": first == "local-no-response"},
            },
        )
    check_clearance({point}, [packet] * len(evidence), evidence, paired=True)


@pytest.mark.parametrize(
    "case", ["duplicate", "reuse", "third", "other", "collision", "unmatched", "missing"]
)
def test_clearance_rejects_unexplained_packets_and_incomplete_evidence(case):
    point = "analog-value,8"
    slot = {"object": point, "property_id": 75}
    missed = {**slot, "status": "timeout", "invoke_id": 18}
    reply = {
        **slot,
        "status": "native_error",
        "request_diagnostics": {},
        "invoke_id": 19,
        "transport_evidence": {"matched": True},
        "native_error": {"errorClass": {"value": 1}, "errorCode": {"value": 31}},
    }
    rows = {
        "duplicate": [{**reply, "invoke_id": 17}, reply],
        "reuse": [missed, {**reply, "invoke_id": 18}],
        "third": [{**missed, "invoke_id": 17}, missed, reply],
        "other": [{**missed, "object": "analog-value,9"}, reply],
        "collision": [missed, {**reply, "status": "ok"}],
        "unmatched": [missed, {**reply, "transport_evidence": None}],
        "missing": [reply],
    }[case]
    with pytest.raises(AssertionError):
        check_clearance({point}, [(2, 8)] * max(2, len(rows)), rows, paired=True)


async def installed(native_link, monkeypatch, *, paired=False):
    peer, _, _, service, target = native_link
    prepare(peer, allocated_count=1300)
    peer_tools.collect_before_restore(service, monkeypatch)
    kwargs = {"parallel_fan": True, "method": "controller-time", "centered": True}
    clock = await peer_tools.trial(service, peer, target, "clock-30", monkeypatch, **kwargs)
    flow = await peer_tools.trial(service, peer, target, "airflow-30", monkeypatch, **kwargs)
    baseline = merged(peer.files)[0]
    source = await peer_tools.capture(service, target, "fan-grouped")
    opts = dict(
        **target, **source, sampling="alternating-pulses", parallel_fan=True, first_instance=FIRST
    )
    image, info = group.draft.from_captures(
        service,
        group.draft.RetainedDraft(
            **opts,
            operation_id="parallel-local-review",
            prototype_source="built-in",
            purpose="observe",
            layout="ordered-activities",
            include_identifier_counts=True,
        ),
    )
    peer.decode_image(image)
    peer.expected_fan_identifiers = set(info["compilation"]["added_objects"])
    req = group.GroupedReview(
        **opts,
        operation_id="parallel-grouped-review",
        paired_allocation_reads=paired,
        clock_receipt=clock,
        flow_receipt=flow,
        draft_review_sha256=info["review_sha256"],
    )
    before = len(peer.clearance_reads)
    evidence = []
    read_property = PropertyEvidence.read

    async def record_read(reader, *args, **kwargs):
        value, row = await read_property(reader, *args, **kwargs)
        if row["property_id"] == 75 and row["object"] in peer.expected_fan_identifiers:
            evidence.append(row)
        return value, row

    if paired:
        monkeypatch.setattr(PropertyEvidence, "read", record_read)
    plan = await group.review(service, req)
    assert plan["grouped_request"]["parallel_fan"] is True
    assert plan["live_review"]["values"]["fan_status"] == 0
    assert plan["live_review"]["values"]["fan_command"] == 0
    check_clearance(
        peer.expected_fan_identifiers, peer.clearance_reads[before:], evidence, paired=paired
    )
    before = len(peer.clearance_reads)
    evidence.clear()
    apply = group.GroupedApply(
        operation_id="apply-parallel-grouped",
        token=plan["token"],
        review_sha256=plan["review_sha256"],
        application_transfer_confirmed=True,
        grouped_observation_confirmed=True,
    )
    # The UDP peer and client share a test loop. After reconstructing the
    # grouped drawing, collect discarded objects outside the timed backup
    # exchanges. Keep the real capture, every packet and the 100 ms deadline.
    capture = service.capture_session

    async def before_backup(*args, **kwargs):
        gc.collect()
        return await capture(*args, **kwargs)

    monkeypatch.setattr(service, "capture_session", before_backup)
    result = await service.apply_reviewed(apply, default_edit=False, inline_kind=group.KIND)
    assert result["result"]["status"] == "verified", result["result"]
    intent = result["intent"]
    assert group.reconstruct(service, intent) == image == peer.files[3]
    check_clearance(
        peer.expected_fan_identifiers, peer.clearance_reads[before:], evidence, paired=paired
    )
    req = intent["grouped_request"]
    with pytest.raises(ValueError, match="parallel fan"):
        group.reconstruct(service, {**intent, "grouped_request": {**req, "parallel_fan": False}})
    return result, source, baseline


@pytest.mark.asyncio
@pytest.mark.parametrize("paired", [False, True])
async def test_verified_grouped_fan_install_observe_and_restore(native_link, monkeypatch, paired):
    peer, _, _, service, target = native_link
    result, source, original = await installed(native_link, monkeypatch, paired=paired)
    await check_receipt(
        peer, service, target, monkeypatch, result, method="controller-time", centered=True
    )
    await peer_tools.original(service, peer, target, "parallel-grouped", source, original)


@pytest.mark.parametrize("name", ["fan_command", "fan_contact", "fan_requested", "fan_proven"])
def test_validate_types_and_reliability_for_parallel_inputs(name):
    from bacpypes3.basetypes import (
        ReadAccessResult,
        ReadAccessResultElement,
        ReadAccessResultElementChoice,
    )
    from bacpypes3.constructeddata import Any
    from bacpypes3.primitivedata import Boolean, Enumerated, Real
    from bms_tool.native_inline_activation import sample_values

    physical = name in ("fan_command", "fan_contact")
    signal = "binary-input,11" if physical else "560,71"

    def sample(value, quality=0):
        attributes = [
            ReadAccessResultElement(
                propertyIdentifier=pid,
                readResult=ReadAccessResultElementChoice(propertyValue=Any(v)),
            )
            for pid, v in ((85, value), (103, Enumerated(quality)))
        ]
        return sample_values(
            {name: [signal, 85]},
            [ReadAccessResult(objectIdentifier=signal, listOfResults=attributes)],
        )

    active = Enumerated(1) if physical else Boolean(True)
    assert sample(active) == {name: True}
    with pytest.raises(ValueError, match="unreliable"):
        sample(active, 1)
    for wrong in (Real(0), Enumerated(2), Boolean(True) if physical else Enumerated(1)):
        with pytest.raises(ValueError, match="observation"):
            sample(wrong)


def test_retained_parallel_review_rejects_incompatible_layout():
    identity, _, options, _ = inputs()
    request = dict(
        device=identity["device"],
        router="192.0.2.1",
        address="1:1",
        dnet=1,
        capture_id="a" * 32,
        snapshot_sha256="b" * 64,
        first_instance=options.first_instance,
        operation_id="parallel-draft-layout",
        parallel_fan=True,
        prototype_source="built-in",
        layout="ordered-activities",
        sampling="alternating-pulses",
    )
    assert group.draft.RetainedDraft(**request).parallel_fan is True
    for diff in ({"layout": "flat"}, {"sampling": "paired"}, {"prototype_source": "capture"}):
        with pytest.raises(ValueError, match="parallel fan"):
            group.draft.RetainedDraft(**{**request, **diff})
