"""Checks on independently maintained airflow and proposed output samples."""

import gc
import math
from copy import deepcopy
from types import MethodType

import pytest
from bacpypes3.apdu import ReadPropertyMultipleACK
from bacpypes3.basetypes import (
    ReadAccessResult,
    ReadAccessResultElement,
    ReadAccessResultElementChoice,
)
from bacpypes3.constructeddata import Any
from bacpypes3.primitivedata import Boolean, Enumerated, Real
from bms_tool import native_inline_grouped_readback as run
from bms_tool import native_window_log as log
from bms_tool import native_window_observation as sampler
from bms_tool.moi_identity import MoiIdentity

from .test_native_observation_file import lose_file_reply
from .test_native_window_evidence import series, timed_items, timed_peer
from .test_native_window_registers import history


@pytest.mark.parametrize("bad", [5.0, 1.0, 2, True, float("nan"), None])
def test_observation_rejects_an_ineffective_phase_timer(bad):
    plan = {
        "even_hold": {"object": "558,1", "seconds": 2.0},
        "odd_hold": {"object": "558,2", "seconds": 2.0},
    }
    sample = {k: 2.0 for k in run.duration_signals(plan)}
    run.check_durations(plan, sample)
    for signal in sample:
        with pytest.raises(ValueError, match="timer duration"):
            run.check_durations(plan, {**sample, signal: bad})
    with pytest.raises(ValueError, match="timer duration"):
        run.check_durations(plan, {**sample, "unknown": 5.0})
    with pytest.raises(ValueError, match="timer duration"):
        run.check_durations(plan, {})


def limits(tick):
    second = int(tick)
    mean = 0.0 if second < 12 else 43.0
    duct = 101.0 if second < 33 else (121.0 if second < 39 else 126.0)
    return {
        "clock": (-second) % 60 or 60,
        "closing_clock": (-second) % 60 or 60,
        "demand": 95.0,
        "limit": 125.0,
        "threshold": 30.0,
        "mean": mean,
        "count": 30.0,
        "duct": duct,
        "ready": True,
        "permit": mean >= 30 and duct < 125,
        "proposed_valve": max(0.0, min(95.0, (second - 11) * 5, (125 - duct) * 10)),
        "actual_valve": 97.0,
    }


def control():
    return [
        {"requested": t, "received": t + 0.1, **limits(t)}
        for v in range(95)
        if (t := 0.5 * v + 0.1) > 0
    ]


@pytest.mark.parametrize("row", [1, 70, 85])
def test_airflow_indication_still_rejects_a_single_unsafe_valve_proposal(row):
    from .test_native_window_stamps import indication_capture

    _, window, selectors, slots, calibration, timing, device = indication_capture(
        lambda tick: 0.0 if tick < 40 else 50.0
    )
    refs = {"window": selectors, "control": limits(1), "registers": slots}
    output = control()

    def compare():
        return run.compare(
            refs, window, output, calibration=calibration, timing=timing, device=device
        )

    assert compare()["status"] == "matched"
    output[row]["proposed_valve"] = 90.0
    result = compare()
    assert result["window"]["status"] == "matched"
    assert result["status"] == "mismatch"
    assert result["proposed_output"]["errors"]["above_allowed"] == 1


def test_routed_slow_proposal_requires_matching_ticks_and_full_history():
    rows = [{"requested": t, "received": t + 1.25, **limits(t)} for t in range(0, 81, 2)]
    rows[-1]["received"] = 85
    ordinary = run.compare_control(rows, limits(0))
    assert ordinary["status"] == "mismatch"
    assert ordinary["errors"] == {"observation_interruption": 1}
    result = run.compare_control(rows, limits(0), routed=True)
    assert result["status"] == "matched" and result["stable_reads"] == len(rows)
    rows[-1]["received"] += 0.001
    assert run.compare_control(rows, limits(0), routed=True)["errors"] == {
        "observation_interruption": 1
    }
    rows[-1]["received"] = 85
    rows[-1]["closing_clock"] -= 1
    result = run.compare_control(rows, limits(0), routed=True)
    assert result["stable_reads"] == len(rows) - 1
    assert run.compare_control(rows[:29], limits(0), routed=True)["status"] == "inconclusive"


@pytest.mark.parametrize("index", [0, 17, 19])
def test_routed_valve_never_relaxes_flow_taper_or_cutoff(index):
    rows = [{"requested": t, "received": t + 1.25, **limits(t)} for t in range(0, 81, 2)]
    rows[index]["proposed_valve"] += 1
    result = run.compare_control(rows, limits(0), routed=True)
    assert result["status"] == "mismatch" and result["errors"]["above_allowed"] == 1


def test_distinguish_actual_valve_and_qualified_proposal():
    window, selectors, slots = history()
    refs = {"window": selectors, "control": limits(1), "registers": slots}
    result = run.compare(refs, window, control())
    assert result["status"] == "matched", result
    reading = result["proposed_output"]
    assert all(
        reading[k] > 0
        for k in ("taper_reads", "low_flow_reads", "at_limit_reads", "positive_proposals")
    )
    rows = control()
    assert run.compare_control(rows[:12], refs["control"])["status"] == "inconclusive"
    window[100]["mean"] += 1
    assert run.compare(refs, window, control())["status"] == "mismatch"


@pytest.mark.parametrize(
    ("index", "edit", "cause"),
    [
        (4, {"permit": True}, "unsafe_permission"),
        (7, {"proposed_valve": 9}, "above_allowed"),
        (24, {"proposed_valve": 15}, "opening_rate"),
        (55, {"mean": 29.9}, "unsafe_permission"),
        (64, {"ready": False}, "inconsistent_history"),
        (70, {"proposed_valve": 41}, "above_allowed"),
        (80, {"permit": True}, "unsafe_permission"),
        (88, {"proposed_valve": 1}, "above_allowed"),
        (5, {"threshold": 21}, "tuning_changed"),
        (9, {"limit": 126}, "tuning_changed"),
        (72, {"actual_valve": 102}, "output_range"),
        (62, {"clock": 15}, "clock_disagreement"),
    ],
)
def test_detect_unsafe_proposals_and_bad_signals(index, edit, cause):
    rows = control()
    rows[index].update(edit)
    result = run.compare_control(rows, limits(0))
    assert result["status"] == "mismatch" and cause in result["errors"]


def test_frozen_closed_valve_is_detected_and_low_load_is_reported():
    rows = control()
    for row in rows:
        row["proposed_valve"] = 0.0
    outcome = run.compare_control(rows, limits(0))
    assert outcome["errors"]["no_response_to_demand"] > 0
    for row in rows:
        row["demand"] = 0.0
    no_load = run.compare_control(rows, limits(0))
    assert no_load["positive_proposals"] == 0 and not no_load["errors"]


def test_require_recovery_margin_after_a_high_limit_event():
    rows = control()
    rows[-1].update(duct=124.5, permit=True)
    assert run.compare_control(rows, limits(0))["errors"]["premature_recovery"] == 1
    rows[-1]["duct"] = 123
    assert not run.compare_control(rows, limits(0))["errors"]


def test_invalid_signals_never_verify():
    for changed in ({"permit": 2}, {"duct": math.inf}, {"unexpected": 2}, {"mean": True}):
        rows = control()
        rows[0].update(changed)
        with pytest.raises(ValueError):
            run.compare_control(rows, limits(0))


async def check_receipt(
    peer,
    service,
    target,
    monkeypatch,
    result,
    *,
    after_proof=None,
    method="registers",
    centered=False,
    routed=False,
    recovery_id=None,
    extra_reads=1,
):
    intent = result["intent"]
    original = peer.files.copy()
    keys = run.selection(original[3], intent["compilation"])
    guarded = intent["grouped_request"].get("sampling") == "guarded-second"
    check_timers = (
        guarded or centered or intent["grouped_request"].get("sampling") == "alternating-pulses"
    )
    duration_requests = []
    actual = MoiIdentity(original[3])
    programmed = {}
    for ref, record in actual.reader.records.items():
        obj = actual.reader.scalar(record, 75)
        if record["class_id"] == 558 and obj in intent["compilation"]["added_objects"]:
            (duration,) = [
                actual.reader.scalar(port, 3113)
                for key, port in actual.reader.records.items()
                if key.rpartition(".")[0] == ref and actual.reader.scalar(port, 3365) == 1080
            ]
            programmed[obj] = duration
    assert sorted(programmed.values()) == ([2, 2] if guarded else []) + [5, 5, 30, 60]
    opts = run.GroupedReadback(
        **target,
        receipt_id=intent["id"],
        recovered_valve_receipt_id=recovery_id,
        operation_id="read-grouped-evidence",
        method=method,
        recover_missing_file_reply=method == "controller-time",
        max_extra_file_reads=extra_reads,
        centered_registers=centered,
        verify_timer_durations=check_timers,
        airflow_indication=routed,
        routed_valve_reads=routed,
        include_network_inputs=check_timers,
    )
    with pytest.raises(ValueError, match="this station"):
        run.reviewed(service, opts.model_copy(update={"device": "device,303"}))
    with pytest.raises(ValueError, match="latest"):
        run.latest(service, intent, original[3])
    with monkeypatch.context() as local:
        tick = timed_peer(
            peer, keys["window"], local, mode="airflow-30", registers=keys["registers"]
        )
        readings = series("airflow-30", 200)
        control_begin = None

        async def multiple(self, request):
            nonlocal control_begin
            items = request.listOfReadAccessSpecs
            if int(items[0].listOfPropertyReferences[0].propertyIdentifier) == 75:
                from .test_native_inline_grouped import absent

                return await absent(self, request)
            if int(items[0].listOfPropertyReferences[0].propertyIdentifier) == 1080:
                assert check_timers
                results = []
                pairs = []
                for item in items:
                    key = str(item.objectIdentifier)
                    pid, quality = (
                        int(p.propertyIdentifier) for p in item.listOfPropertyReferences
                    )
                    assert key in programmed and pid in (1080, 3631) and quality == 103
                    pairs.append((key, pid))
                    fields = [
                        ReadAccessResultElement(
                            propertyIdentifier=p,
                            readResult=ReadAccessResultElementChoice(propertyValue=Any(v)),
                        )
                        for p, v in ((pid, Real(programmed[key])), (103, Enumerated(0)))
                    ]
                    results.append(
                        ReadAccessResult(
                            objectIdentifier=item.objectIdentifier, listOfResults=fields
                        )
                    )
                assert len(pairs) == len(set(pairs)) == len(programmed) * 2
                assert all(a[0] != b[0] for a, b in zip(pairs, pairs[1:], strict=False))
                duration_requests.append(pairs)
                return await self.response(
                    ReadPropertyMultipleACK(context=request, listOfReadAccessResults=results)
                )
            items, stamp = timed_items(request, tick.now)
            is_control = str(items[1].objectIdentifier) == keys["control"]["count"][0]
            assert (stamp is not None) == (method == "controller-time" and not is_control)
            if is_control:
                if control_begin is None:
                    control_begin = tick.now
                current = limits(tick.now - control_begin)
                if intent["grouped_request"].get("early_taper") or intent["grouped_request"].get(
                    "low_gain"
                ):
                    # Independent peer response. After 27 seconds of demand the
                    # fixture reaches the discharge trip, with an immediate cut.
                    seconds = int(tick.now - control_begin)
                    current["proposed_valve"] = (
                        max(0, seconds - 11) / 8 if current["permit"] else 0.0
                    )
                if intent["grouped_request"].get("low_gain"):
                    cap = max(0, 0.8 * (current["limit"] - current["duct"]))
                    current["proposed_valve"] = min(current["proposed_valve"], cap)
                if getattr(tick, "connected_valve", False):
                    current["actual_valve"] = current["proposed_valve"]
                lookups = keys["control"]
                if intent["compilation"].get("heat_proof") == "fan-status":
                    # With flow and a call for heat but no current, the independent
                    # peer must report no permission and a closed valve.
                    current.update(
                        fan_contact=False, fan_proven=False, permit=False, proposed_valve=0.0
                    )
                    if getattr(tick, "connected_valve", False):
                        current["actual_valve"] = 0.0
                elif intent["compilation"].get("heat_proof") == "fan-command":
                    current.update(
                        fan_command=False, fan_requested=False, permit=False, proposed_valve=0.0
                    )
                    if getattr(tick, "connected_valve", False):
                        current["actual_valve"] = 0.0
                elif "fan_command" in lookups:
                    current.update(
                        fan_command=False, fan_contact=False, fan_requested=False, fan_proven=False
                    )
                if getattr(tick, "permission_inputs", False):
                    lookups = dict(lookups)
                    last = lookups.pop("closing_clock")
                    for key, label in (
                        ("heat_enable", "HTG-EN"),
                        ("flow_proof", "Inline proven average airflow"),
                        ("temperature_proof", "Inline valid discharge permit"),
                    ):
                        (oid,) = [
                            actual.reader.scalar(row, 75)
                            for row in actual.records
                            if actual.reader.scalar(row, 2390) == label
                            and (
                                actual.reader.scalar(row, 75) == "binary-value,21"
                                if key == "heat_enable"
                                else row["class_id"] == 559
                            )
                        ]
                        lookups[key] = [oid, 85]
                    lookups["closing_clock"] = last
                    current.update(
                        heat_enable=True,
                        flow_proof=current["mean"] >= current["threshold"],
                        temperature_proof=current["duct"] < current["limit"],
                    )
            else:
                second = int(tick.now)
                current = dict(readings[second * 2])
                lookups = dict(keys["window"])
                if len(items) == 2:
                    lookups = {k: lookups[k] for k in ("clock", "closing_clock")}
                last = lookups.pop("closing_clock")
                for item in items[len(lookups) : -1]:
                    key = str(item.objectIdentifier)
                    index = keys["registers"].index(key)
                    when = second - (index + second) % 30 - 1
                    current[key] = 2 + (when * 19) % 157
                    lookups[key] = [key, 85]
                lookups["closing_clock"] = last
            results = []
            for item, (key, (obj, pid)) in zip(items, lookups.items(), strict=True):
                assert str(item.objectIdentifier) == obj
                assert [int(ref.propertyIdentifier) for ref in item.listOfPropertyReferences] == [
                    pid,
                    103,
                ]
                value = (
                    Boolean(current[key])
                    if key
                    in (
                        "ready",
                        "permit",
                        "odd",
                        "temperature_proof",
                        "flow_proof",
                        "fan_requested",
                        "fan_proven",
                    )
                    else Enumerated(int(current[key]))
                    if key in ("heat_enable", "fan_contact", "fan_command")
                    else Real(current[key])
                )
                attrs = [
                    ReadAccessResultElement(
                        propertyIdentifier=p,
                        readResult=ReadAccessResultElementChoice(propertyValue=Any(v)),
                    )
                    for p, v in ((pid, value), (103, Enumerated(0)))
                ]
                results.append(
                    ReadAccessResult(objectIdentifier=item.objectIdentifier, listOfResults=attrs)
                )
            if stamp is not None:
                results = [stamp, *results, stamp]
            tick.now += 0.11
            tick.polls += 1
            await self.response(
                ReadPropertyMultipleACK(context=request, listOfReadAccessResults=results)
            )

        local.setattr(peer, "do_ReadPropertyMultipleRequest", MethodType(multiple, peer))
        local.setattr(run, "time", sampler.time)
        local.setattr(run, "asyncio", sampler.asyncio)
        starts = []
        ordinary = peer.do_AtomicReadFileRequest

        early = {}

        async def ignore_closing_read(packet):
            offset = int(packet.accessMethod.streamAccess.fileStartPosition)
            if offset and len(starts) == 1 and (offset in early or len(early) < extra_reads - 1):
                early.setdefault(offset, []).append(packet.apduInvokeID)
                if len(early[offset]) == 1:
                    return await lose_file_reply(peer, local, ordinary, packet)
            if packet.accessMethod.streamAccess.fileStartPosition == 0:
                starts.append(packet.apduInvokeID)
                if len(starts) == 2:
                    return await lose_file_reply(peer, local, ordinary, packet)
            return await ordinary(packet)

        if method == "controller-time":
            local.setattr(peer, "do_AtomicReadFileRequest", ignore_closing_read)
        gc.collect()
        proof = await run.observe(service, opts)
        if check_timers:
            assert proof["network_inputs"] == {
                "read_only": True,
                "inputs": [],
                "missed_reads": [],
                "status": "not-coordinated",
            }
        else:
            assert "network_inputs" not in proof
        if check_timers:
            assert len(duration_requests) == 2 and duration_requests[0] == duration_requests[1]
            measured = proof["timer_durations"]
            assert measured["before"] == measured["after"]
            assert {x["object"]: x["seconds"] for x in measured["plan"].values()} == programmed
            for change in ("before", "after", "plan"):
                wrong = deepcopy(measured)
                if change == "plan":
                    wrong[change]["history"]["object"] = "558,4012345"
                else:
                    wrong[change]["history_effective"] = 31.0
                with pytest.raises(ValueError, match="timer duration"):
                    run.replay_durations(original[3], intent, wrong)
        else:
            assert not duration_requests and "timer_durations" not in proof
        if method == "controller-time":
            *opening, event = proof["file_read_recovery"]
            assert len(opening) == len(early) == extra_reads - 1
            if extra_reads > 1:
                assert proof["max_extra_file_reads"] == extra_reads
            else:
                assert "max_extra_file_reads" not in proof
            for checked in opening:
                assert checked["verified"]
                assert early[checked["offset"]] == [
                    checked["original_invoke_id"],
                    checked["additional_invoke_id"],
                ]
            assert not peer.asap.serverTransactions
            assert len(starts) == 3 and event["verified"] and event["offset"] == 0
            assert starts[1:] == [event["original_invoke_id"], event["additional_invoke_id"]]
        else:
            assert "file_read_recovery" not in proof
        assert ("clock_alignment" in proof) is (method in ("aligned", "controller-time"))
        assert ("controller_time" in proof) is (method == "controller-time")
        assert ("register_layout" in proof.get("controller_time", {})) is centered
        assert proof["comparison"]["status"] == "matched", proof["comparison"]
        assert ("routed_valve_reads" in proof) is routed
        assert ("routed_valve_reads" in proof["comparison"]["proposed_output"]) is routed
        assert (
            proof["read_only"]
            and not proof["controls_outputs"]
            and not proof["authorizes_transfer"]
        )
        assert (
            peer.files == original
            and run.latest(service, intent, original[3], recovered_valve_receipt_id=recovery_id)
            == proof
        )
        assert service.storage.receipt(intent["id"])["result"] == result["result"]
        if after_proof is not None:
            await after_proof(proof, tick)
        log.begin(service.storage, intent["id"])
        with pytest.raises(ValueError, match="latest"):
            run.latest(service, intent, original[3])
