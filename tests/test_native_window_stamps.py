"""Controller timestamp verification with independently authored clock and sample data."""

import copy
from itertools import pairwise
from types import SimpleNamespace

import pytest
from bacpypes3.basetypes import (
    ReadAccessResult,
    ReadAccessResultElement,
    ReadAccessResultElementChoice,
)
from bacpypes3.constructeddata import Any
from bacpypes3.primitivedata import Real, Time
from bms_tool import native_observation_reads as reads
from bms_tool import native_window_cadence as cadence
from bms_tool import native_window_observation as sampler
from bms_tool import native_window_stamps as timing
from bms_tool.native_window_registers import MAX_REQUESTS, MAX_SECONDS

from .test_native_window_evidence import series
from .test_native_window_registers import history

DEVICE = "device,12"


def test_centered_schedule_observes_both_sides_of_a_rollover_on_a_variable_route():
    # Independent peer with a repeating delay. Every count can appear
    # without any pair actually straddling a minute boundary.
    travel = (0.54, 0.88, 0.73, 0.55, 0.40, 0.89, 0.70, 0.65)
    clock = timing.Clock(target_rollover=True)
    request = 0.0
    seconds = []
    for i in range(MAX_REQUESTS):
        if request >= MAX_SECONDS:
            break
        response = request + travel[i % len(travel)]
        # The peer samples 80 ms before the reply arrives. Its local
        # fractional clock starts 640 ms ahead of the relative host time.
        start = int((response + 0.64 - 0.08) * 100)
        second = start // 100
        reading = -second % 60 or 60
        row = {
            "requested": request,
            "received": response,
            "clock": reading,
            "closing_clock": reading,
        }
        if clock.add(row, [start, start + 1], calibration=i < cadence.CALIBRATION):
            seconds.append(second)
        delay = clock.delay(calibrating=i + 1 < cadence.CALIBRATION)
        assert cadence.PAUSE <= delay <= 2.5
        request = response + delay

    assert len({s % 60 for s in seconds}) == 60
    assert len(seconds) > len(set(seconds))
    assert any(a % 60 == 0 and b == a + 1 for a, b in pairwise(seconds))
    assert clock.pair and clock.rolled_over


@pytest.mark.parametrize(
    ("latency", "origin"),
    [
        ((0.25, 1.0, 0.4, 0.85), 0.4),
        ((0.95, 1.1, 1.05, 0.35, 0.3), 0.45),
        ((0.4, 1.05, 0.75, 0.75, 0.65, 0.95), 0.65),
        # An alternating pause can consistently miss the shortest reply.
        ((0.85, 0.85, 1.35, 0.55, 1.05), 0.2),
        ((0.7, 0.85, 0.55, 0.7), 0.1),
        ((1.25, 0.55, 1.05, 1.05, 0.85), 0.2),
    ],
)
def test_repeating_route_supplies_two_distinct_reads_in_one_second(latency, origin):
    clock = timing.Clock(target_rollover=True)
    send = 0.0
    measured = []
    for index in range(MAX_REQUESTS):
        if send >= MAX_SECONDS:
            break
        received = send + latency[index % len(latency)]
        stamp = int((received + origin - 0.07) * 100)
        phase = -(stamp // 100) % 60 or 60
        row = dict(requested=send, received=received, clock=phase, closing_clock=phase)
        if clock.add(row, [stamp, stamp + 1], calibration=index < cadence.CALIBRATION):
            measured.append(stamp)
        observed = [stamp // 100 for stamp in measured]
        assert clock.pair == (len(observed) > len(set(observed)))
        pause = clock.delay(calibrating=index + 1 < cadence.CALIBRATION)
        assert cadence.PAUSE <= pause <= 2.5
        send = received + pause

    assert len({s % 60 for s in observed}) == 60
    assert any(a % 60 == 0 and b == a + 1 for a, b in pairwise(observed))
    assert any(a < b and a // 100 == b // 100 for a, b in pairwise(measured))


def test_planning_a_rollover_never_counts_as_observing_one():
    clock = timing.Clock(target_rollover=True)
    # Skip count zero each minute. Planning and repeated calls to delay
    # cannot fill an absent observation.
    for second in range(1, 130):
        if second % 60 == 0:
            continue
        value = -second % 60
        start = second * 100 + (second % 4) * 20
        row = {
            "requested": start / 100 - 0.4,
            "received": start / 100 + 0.1,
            "clock": value,
            "closing_clock": value,
        }
        clock.add(row, [start, start + 1], calibration=False)
        clock.delay()
        assert not clock.rolled_over
    assert not clock.pair


def centered_capture(mode="airflow-30"):
    """Independent values for two older cells, the last cell and its successor."""
    data = capture(mode)
    rows, metadata = data[1], data[5]
    metadata["register_layout"] = "centered"
    previous = None
    for i, row in enumerate(rows):
        for key in list(row):
            if key.startswith("slot_"):
                del row[key]
        if previous is not None:
            now = i // 2
            for offset in (2, 1, 0, -1):
                index = int(previous + offset) % 30
                completed = now - (index + now) % 30 - 1
                row[f"slot_{index}"] = (
                    float((-completed) % 60)
                    if mode == "clock-30"
                    else float(2 + (completed * 19) % 157)
                )
        previous = row["closing_clock"]
    return data


def capture(mode="clock-30"):
    rows, selectors, cells = history(mode, seconds=130, skip=1000)
    metadata = timing.begin(DEVICE)
    calibration = []
    for i in range(cadence.CALIBRATION):
        tick = i - cadence.CALIBRATION
        start = i + (0.07 if i % 2 == 0 else 0.75)
        calibration.append(
            dict(requested=start, received=start + 0.15, clock=-tick, closing_clock=-tick)
        )
        stamp = timing.DAY + tick * 100 + (10 if i % 2 == 0 else 82)
        metadata["bounds"].append([stamp, stamp])
    for j, row in enumerate(rows):
        sec = j // 2
        # One early bracket and one interior bracket, with occasional
        # pairs of interior reads. Both controller times cross midnight.
        pos = 58 if j % 2 else (29 if sec % 7 else 12)
        row["requested"] = sec + cadence.CALIBRATION + pos / 100 - 0.07
        row["received"] = row["requested"] + 0.15
        stamp = sec * 100 + pos
        metadata["bounds"].append([stamp, stamp + 1])
    return mode, rows, selectors, cells, calibration, metadata, DEVICE


@pytest.mark.parametrize("mode", ["airflow-edge", "clock-30", "airflow-30"])
def test_device_time_replays_every_position_and_spans_midnight(mode):
    args = capture(mode)
    original = copy.deepcopy(args)
    result = timing.compare(*args)
    assert result["status"] == "matched" and result["clock_positions"] == 60
    assert result["same_second_pairs"] > 0 and result["excluded_reads"] == 19
    assert result["stable_reads"] + result["excluded_reads"] == len(args[1])
    assert result["max_device_span_hundredths"] == 1
    if mode != "airflow-edge":
        assert result["register_positions"] == 30 and result["compared_means"] >= 10
    assert original == args


@pytest.mark.parametrize("mode", ["clock-30", "airflow-30"])
def test_centered_registers_measure_samples_missed_on_two_adjacent_edges(mode):
    args = centered_capture(mode)
    rows, metadata = args[1], args[5]
    # Every ten seconds, both polls land before settling for two consecutive
    # ticks. Shift them next minute so all 60 phases are covered. No direct
    # sequence of 30 settled samples remains.
    for i, row in enumerate(rows):
        tick, repeat = divmod(i, 2)
        if (tick + (3 if tick >= 60 else 0)) % 10 in (5, 6):
            stamp = tick * 100 + (4 if repeat == 0 else 11)
            row["requested"] = cadence.CALIBRATION + stamp / 100 - 0.03
            row["received"] = row["requested"] + 0.06
            metadata["bounds"][i + cadence.CALIBRATION] = [stamp, stamp + 1]
    result = timing.compare(*args)
    assert result["status"] == "matched", result
    assert result["register_positions"] == 30 and result["compared_means"] >= 70
    assert result["additional_retained_seconds"] == 26
    assert result["excluded_reads"] >= 52
    if mode == "airflow-30":
        # A mean following a two-frame hole must still agree with the
        # independently recovered history.
        rows[2 * 37 + 1]["mean"] += 1.0
        assert timing.compare(*args)["errors"] == {"mean": 1}


def test_centered_evidence_binds_every_cell_to_its_original_time():
    args = centered_capture()
    rows, evidence = args[1], args[5]
    rows[121]["slot_2"] += 1
    assert timing.compare(*args)["errors"] == {"register_changed": 1}
    del evidence["register_layout"]
    with pytest.raises(ValueError, match="addressed registers"):
        timing.compare(*args)
    evidence["register_layout"] = "other"
    with pytest.raises(ValueError, match="controller time brackets"):
        timing.compare(*args)
    normal = capture()
    normal[5]["register_layout"] = "centered"
    with pytest.raises(ValueError, match="addressed registers"):
        timing.compare(*normal)
    edge = capture("airflow-edge")
    edge[5]["register_layout"] = "centered"
    with pytest.raises(ValueError, match="30 registers"):
        timing.compare(*edge)


@pytest.mark.parametrize("method", ["direct", "registers", "aligned", "controller-time"])
def test_centered_option_requires_a_clock_and_a_full_window(method):
    options = SimpleNamespace(method=method, device=DEVICE, centered_registers=True)
    with pytest.raises(ValueError, match="30 registers"):
        timing.prepare(options, "airflow-edge")
    if method == "controller-time":
        assert timing.prepare(options, "airflow-30")["register_layout"] == "centered"
    else:
        with pytest.raises(ValueError, match="controller timing"):
            timing.prepare(options, "airflow-30")


def late_capture(mode):
    data = centered_capture(mode)
    rows, evidence = data[1], data[5]
    evidence["late_check"] = 45
    # Independent clock. Almost every second contains two late readings.
    # Once per eight seconds the first one is earlier, still after 150 ms.
    for i, row in enumerate(rows):
        second, repeat = divmod(i, 2)
        stamp = 100 * second + (90 if repeat else (25 if second % 8 == 0 else 58))
        row["requested"] = cadence.CALIBRATION + stamp / 100 - 0.07
        row["received"] = row["requested"] + 0.15
        evidence["bounds"][i + cadence.CALIBRATION] = [stamp, stamp + 1]
    return data


@pytest.mark.parametrize("mode", ["clock-30", "airflow-30"])
def test_late_check_retains_standard_checks_and_independently_replays_means(mode):
    args = late_capture(mode)
    before = copy.deepcopy(args)
    result = timing.compare(*args)
    late = result["late_replay"]
    assert result["status"] == result["standard_status"] == late["status"] == "matched"
    assert result["settling_hundredths"] == 15 and late["settling_hundredths"] == 45
    assert late["clock_positions"] == 60 and late["register_positions"] == 30
    assert late["same_second_pairs"] > 0 and late["rollovers"] > 0
    assert late["stable_reads"] < result["stable_reads"]
    assert late["compared_means"] >= 100 and before == args
    # Exactly the early frame fails. A successful late reading cannot clear it.
    args[1][2 * 40]["mean"] += 1
    failure = timing.compare(*args)
    assert failure["status"] == failure["standard_status"] == "mismatch"
    assert failure["errors"] == {"mean": 1}
    assert failure["late_replay"]["status"] == "matched"
    before[1][2 * 40 + 1]["mean"] += 1
    failure = timing.compare(*before)
    assert failure["status"] == failure["late_replay"]["status"] == "mismatch"


@pytest.mark.parametrize("mode", ["airflow-30", "clock-30"])
async def test_late_acquisition_uses_measured_time_at_the_peer(monkeypatch, mode):
    await acquire_at_peer(monkeypatch, mode, indication=False)


async def test_airflow_indication_acquisition_and_replay(monkeypatch):
    await acquire_at_peer(monkeypatch, "airflow-30", indication=True)


@pytest.mark.parametrize("missed", [(4,), (23,), (28, 29), (7, 32, 87)])
async def test_indication_recovers_silence_without_inventing_a_reading(monkeypatch, missed):
    await acquire_at_peer(monkeypatch, "airflow-30", indication=True, missed=missed)


async def test_clock_settling_acquisition_keeps_missed_reads_and_replays(monkeypatch):
    await acquire_at_peer(
        monkeypatch, "clock-30", indication=False, missed=(3, 27, 28), clock_settling=True
    )


@pytest.mark.parametrize("mode", ["clock-30", "airflow-30"])
@pytest.mark.parametrize("delayed", [True, False])
async def test_shift_during_acquisition_is_bounded_once_per_trace(monkeypatch, mode, delayed):
    await acquire_at_peer(
        monkeypatch,
        mode,
        indication=mode == "airflow-30",
        clock_settling=mode == "clock-30",
        phase_shift=100 if delayed else -100,
    )


@pytest.mark.parametrize("during", [3, 22])
async def test_slow_timestamped_controller_reads_are_replayable(monkeypatch, during):
    await acquire_at_peer(
        monkeypatch, "clock-30", indication=False, clock_settling=True, slow=during
    )


def test_long_route_has_a_hard_limit_and_needs_both_witnesses():
    sample = dict(requested=0, received=5, clock=3, closing_clock=3)
    with pytest.raises(ValueError, match="Interrupted countdown"):
        cadence.Cadence().add(sample)
    plan = cadence.Cadence(controller_time=True)
    plan.add(sample)
    with pytest.raises(ValueError, match="Interrupted countdown"):
        cadence.Cadence(controller_time=True).add({**sample, "received": 5.001})
    with pytest.raises(ValueError, match="Interrupted countdown"):
        plan.add(dict(requested=8, received=8.1, clock=55, closing_clock=55))


def test_long_routed_read_does_not_hide_a_wide_station_bracket():
    mode, rows, refs, cells, calibration, evidence, device = capture()
    last = rows[-1]
    last["received"] = last["requested"] + 4
    assert (
        timing.compare(mode, rows, refs, cells, calibration, evidence, device)["status"]
        == "matched"
    )
    evidence["bounds"][-1][1] += 11
    with pytest.raises(ValueError, match="brackets are too far apart"):
        timing.compare(mode, rows, refs, cells, calibration, evidence, device)


async def acquire_at_peer(
    monkeypatch, mode, *, indication, missed=(), clock_settling=False, slow=None, phase_shift=0
):
    data = series(mode, 500)
    cells = [f"history-{i}" for i in range(30)]
    signals = {k: [k, 85] for k in data[0] if k not in ("requested", "received")}
    stamp = SimpleNamespace(now=0.0, calls=0)
    trip = (0.30, 0.18, 0.67, 0.33, 0.62, 0.54, 0.19)

    async def pause(delay):
        assert 0.15 <= delay <= 2.5
        stamp.now += delay

    async def peer(native, session, device, keys):
        assert device == DEVICE
        if stamp.calls in missed:
            assert session["track_observation_poll"]
            stamp.now += 4
            stamp.calls += 1
            raise reads.MissingPollReply
        stamp.now += 3.5 if stamp.calls == slow else trip[stamp.calls % len(trip)]
        stamp.calls += 1
        read = int(100 * (stamp.now + 0.54 - 0.07))
        # Simulate a clock adjustment without changing the controller's
        # measured register values or the host's request brackets.
        second = (read - (phase_shift if stamp.calls > 27 else 0)) // 100
        row = data[2 * second].copy()
        for key, (obj, attribute) in keys.items():
            if obj in cells:
                assert attribute == 85
                written = second - (cells.index(obj) + second) % 30
                row[key] = data[2 * written]["sample"]
        return {k: row[k] for k in keys}, [read, read + 1]

    monkeypatch.setattr(sampler, "time", SimpleNamespace(monotonic=lambda: stamp.now))
    monkeypatch.setattr(sampler, "asyncio", SimpleNamespace(sleep=pause))
    monkeypatch.setattr(reads, "asyncio", SimpleNamespace(sleep=pause))
    monkeypatch.setattr(timing, "sample", peer)
    if clock_settling:
        evidence = timing.begin(DEVICE, centered=True, clock_settling=True)
    else:
        evidence = timing.begin(DEVICE, centered=True, late=not indication, indication=indication)
    calibration = []
    native = SimpleNamespace(path=SimpleNamespace(_guard=lambda _: None))
    session = {}
    rows = await sampler.trace_registers(
        native, session, mode, signals, cells, calibration=calibration, timing=evidence
    )
    assert not session
    assert stamp.calls - len(missed) == len(rows) + len(calibration) == len(evidence["bounds"])
    result = timing.compare(mode, rows, signals, cells, calibration, evidence, DEVICE)
    assert result["status"] == "matched", result
    if phase_shift:
        assert result["realignments"] > 0
        with pytest.raises(ValueError, match="common countdown origin"):
            cadence.validate(calibration, rows, controller_time=True)
    if missed:
        assert result["missed_polls"] == len(missed)
        assert [v[0] for v in evidence["missed_polls"]] == [i - j for j, i in enumerate(missed)]
        for _, start, stop in evidence["missed_polls"]:
            assert stop - start == pytest.approx(4)
        unrecorded = dict(evidence)
        del unrecorded["missed_polls"]
        with pytest.raises(ValueError, match="Interrupted countdown"):
            timing.compare(mode, rows, signals, cells, calibration, unrecorded, DEVICE)
    if indication:
        assert result["airflow_indication"]["agreement"] == 1.0
        assert result["time_source"] == timing.INDICATION
    elif clock_settling:
        assert result["settling_hundredths"] == 45
        assert result["time_source"] == timing.CLOCK_SETTLING
        assert result["clock_positions"] == 60
        assert result["allowed_countdown_difference_hundredths"] == 500
    else:
        assert result["late_replay"]["status"] == "matched"


def clock_capture():
    data = late_capture("clock-30")
    data[5].pop("late_check")
    data[5]["profile"] = "clock-settling/1"
    return data


def test_clock_settling_retains_early_mean_and_requires_later_exact_coverage():
    data = clock_capture()
    rows = data[1]
    rows[16]["mean"] = rows[15]["mean"]
    before = copy.deepcopy(data)
    result = timing.compare(*data)
    assert result["status"] == "matched" and not result["errors"]
    assert result["early_previous_mean_reads"] == [16]
    assert result["standard_replay"]["errors"] == {"mean": 1}
    assert result["standard_replay"]["status"] == "mismatch"
    assert result["clock_positions"] == 60 and result["register_positions"] == 30
    assert data == before
    data[5]["profile"] = timing.PROFILE
    assert timing.compare(*data)["status"] == "mismatch"


@pytest.mark.parametrize("fault", ["late", "arbitrary", "sample", "register", "parity"])
def test_clock_settling_preserves_disagreements(fault):
    data = clock_capture()
    rows = data[1]
    if fault == "late":
        rows[17]["mean"] = rows[15]["mean"]
    elif fault == "arbitrary":
        rows[16]["mean"] += 4
    elif fault == "sample":
        rows[16]["sample"] += 1
    elif fault == "register":
        key = next(k for k in rows[16] if k.startswith("slot_"))
        rows[16][key] += 1
    else:
        rows[16]["odd"] = not rows[16]["odd"]
    result = timing.compare(*data)
    assert result["status"] == "mismatch" and result["errors"]


def test_clock_settling_cannot_credit_a_missing_late_position():
    data = clock_capture()
    for second in (8, 68, 128):
        for repeat, fraction in enumerate((25, 43)):
            i = 2 * second + repeat
            stamp = second * 100 + fraction
            row = data[1][i]
            row["requested"] = cadence.CALIBRATION + stamp / 100 - 0.07
            row["received"] = row["requested"] + 0.15
            data[5]["bounds"][i + cadence.CALIBRATION] = [stamp, stamp + 1]
    result = timing.compare(*data)
    assert result["status"] == "inconclusive"
    assert result["clock_positions"] == 59
    assert result["standard_replay"]["status"] == "matched"


def test_clock_settling_is_separate_from_airflow_and_strict_modes():
    options = SimpleNamespace(
        method="controller-time", device=DEVICE, centered_registers=True, clock_settling=True
    )
    assert timing.prepare(options, "clock-30")["profile"] == "clock-settling/1"
    for mode in ("airflow-30", "airflow-edge"):
        with pytest.raises(ValueError, match="settling"):
            timing.prepare(options, mode)
    for flag in ("late_samples", "airflow_indication"):
        with pytest.raises(ValueError, match="settling"):
            timing.prepare(SimpleNamespace(**vars(options), **{flag: True}), "clock-30")
    with pytest.raises(ValueError, match="settling"):
        timing.begin(DEVICE, clock_settling=True)
    wrong = centered_capture("airflow-30")
    wrong[5]["profile"] = "clock-settling/1"
    with pytest.raises(ValueError, match="brackets"):
        timing.compare(*wrong)


def test_clock_settling_rejects_previous_mean_at_an_uncertain_boundary():
    data = clock_capture()
    row = data[1][16]
    row["mean"] = data[1][15]["mean"]
    # The timestamp can straddle the 450 ms cutoff after alignment.
    row["requested"] += 0.18
    row["received"] += 0.18
    times = data[5]["bounds"][16 + cadence.CALIBRATION]
    times[:] = [v + 18 for v in times]
    result = timing.compare(*data)
    assert result["status"] == "mismatch" and result["errors"]
    assert not result["early_previous_mean_reads"]


def test_clock_settling_never_hides_a_late_failure_at_the_same_position():
    data = clock_capture()
    data[1][16]["mean"] = data[1][17]["mean"] = data[1][15]["mean"]
    result = timing.compare(*data)
    assert result["early_previous_mean_reads"] == [16]
    assert result["standard_replay"]["errors"]["mean"] == 2
    assert result["status"] == "mismatch" and result["errors"]["mean"] == 1


def test_late_check_cannot_borrow_a_pair_from_the_standard_check():
    args = centered_capture("airflow-30")
    args[5]["late_check"] = 45
    result = timing.compare(*args)
    assert result["standard_status"] == "matched"
    assert result["status"] == result["late_replay"]["status"] == "inconclusive"
    assert not result["late_replay"]["same_second_pairs"]


def test_late_sampling_is_a_fixed_controller_time_option():
    config = SimpleNamespace(
        device=DEVICE, method="controller-time", centered_registers=True, late_samples=True
    )
    assert timing.prepare(config, "airflow-30")["late_check"] == 45
    config.centered_registers = False
    with pytest.raises(ValueError, match="centered registers"):
        timing.prepare(config, "airflow-30")
    with pytest.raises(ValueError, match="centered registers"):
        timing.begin(DEVICE, late=True)
    args = late_capture("airflow-30")
    for invalid in (None, False, 45.0, 1, 44, 46, "45"):
        args[5]["late_check"] = invalid
        with pytest.raises(ValueError, match="controller time brackets"):
            timing.compare(*args)
    regular = capture()
    regular[5]["late_check"] = 45
    with pytest.raises(ValueError, match="controller time brackets"):
        timing.compare(*regular)


def indication_capture(flow):
    data = centered_capture()
    rows, metadata = data[1], data[5]
    metadata["profile"] = timing.INDICATION
    for index, row in enumerate(rows):
        now = index // 2
        row.update(
            flow=flow(now),
            sample=flow(now - 1),
            even_track=flow(now - now % 2),
            odd_track=flow(now - 1 + now % 2),
            mean=sum(flow(i) for i in range(now - 30, now)) / 30,
        )
        for key in row:
            if key.startswith("slot_"):
                address = int(key[5:])
                row[key] = flow(now - (now + address) % 30 - 1)
    return data


@pytest.mark.parametrize("value", [0.0, 29.99, 30.0, 80.0])
def test_indication_accepts_a_steady_source_without_claiming_a_transition(value):
    args = indication_capture(lambda _: value)
    comparison = timing.compare(*args)
    assert comparison["status"] == "matched"
    evidence = comparison["airflow_indication"]
    assert comparison["distinct_inputs"] == 1
    assert evidence["comparisons"] == evidence["agreements"] == 101
    assert evidence["below" if value < 30 else "at_or_above"] == 101
    assert evidence["agreement"] == 1 and evidence["numeric_differences"] == 0
    args[5]["profile"] = timing.PROFILE
    assert timing.compare(*args)["status"] == "inconclusive"


def test_indication_counts_rise_and_fall_and_keeps_exact_replay_distinct():
    args = indication_capture(lambda tick: 80.0 if 35 <= tick < 78 else 0.0)
    for row in args[1]:
        row["mean"] += 0.25
    result = timing.compare(*args)
    assert result["status"] == "matched"
    outcome = result["airflow_indication"]
    assert outcome["below"] > 30 and outcome["at_or_above"] > 30
    assert outcome["numeric_differences"] == 101
    assert result["maximum_mean_error"] == pytest.approx(0.25)
    args[5]["profile"] = timing.PROFILE
    strict = timing.compare(*args)
    assert strict["status"] == "mismatch" and strict["errors"]["mean"] > 0


@pytest.mark.parametrize("errors", [10, 11])
def test_indication_uses_one_vote_per_second_and_ninety_percent(errors):
    args = indication_capture(lambda _: 30.0)
    # Exactly 100 windows. A single bad repeat counts against the whole second.
    del args[1][-2:]
    del args[5]["bounds"][-2:]
    for second in range(30, 30 + errors):
        args[1][2 * second + 1]["mean"] = 29.8
    result = timing.compare(*args)
    assert result["airflow_indication"]["agreement"] == (100 - errors) / 100
    assert result["airflow_indication"]["false_low"] == errors
    assert result["status"] == ("matched" if errors == 10 else "mismatch")


@pytest.mark.parametrize("error", ["false_positive", "negative", "inconsistent", "wrong_phase"])
def test_indication_does_not_excuse_a_bad_read_or_false_positive_at_zero(error):
    args = indication_capture(lambda _: 0.0)
    row = args[1][121]
    if error == "false_positive":
        row["mean"] = 30.0
    if error == "negative":
        row["mean"] = -1.0
    if error == "inconsistent":
        row["slot_2"] += 7.0
    if error == "wrong_phase":
        row["phase"] += 1
    result = timing.compare(*args)
    assert result["status"] == "mismatch" and result["errors"]


def test_indication_keeps_a_whole_trace_limit_across_realignments():
    clock = timing.Clock(indication=True)

    def read(at):
        row = dict(requested=at / 100, received=at / 100 + 0.01, clock=10, closing_clock=10)
        return clock.add(row, [at, at], calibration=False)

    read(0)
    for pos in range(100, 601, 100):
        read(pos)
    assert clock.difference == 500 and clock.realignments > 1
    with pytest.raises(ValueError, match="clock and countdown"):
        read(601)


def test_indication_tolerates_ten_hundredths_and_excludes_the_uncertain_read():
    for indication in (True, False):
        clock = timing.Clock(indication=indication)
        clock.add(
            dict(requested=0, received=0.01, clock=2, closing_clock=2), [0, 0], calibration=True
        )
        row = dict(requested=1.1, received=1.2, clock=2, closing_clock=2)
        if indication:
            assert not clock.add(row, [110, 110], calibration=False)
            assert clock.difference == 10
        else:
            with pytest.raises(ValueError, match="clock and countdown"):
                clock.add(row, [110, 110], calibration=False)


def test_indication_is_restricted_to_centered_airflow_evidence():
    config = SimpleNamespace(
        device=DEVICE, method="controller-time", centered_registers=True, airflow_indication=True
    )
    assert timing.prepare(config, "airflow-30")["profile"] == timing.INDICATION
    with pytest.raises(ValueError, match="indication"):
        timing.prepare(config, "clock-30")
    args = centered_capture("clock-30")
    args[5]["profile"] = timing.INDICATION
    with pytest.raises(ValueError, match="brackets"):
        timing.compare(*args)
    config.late_samples = True
    with pytest.raises(ValueError, match="indication"):
        timing.prepare(config, "airflow-30")
    args = indication_capture(lambda _: 37.0)
    del args[1][60:]
    del args[5]["bounds"][60 + cadence.CALIBRATION :]
    assert timing.compare(*args)["status"] == "inconclusive"


def test_timing_is_blind_to_the_value_and_rejects_an_interior_error():
    args = capture()
    rows = args[1]
    good = timing.compare(*args)
    rows[1]["mean"] += 1
    bad = timing.compare(*args)
    assert bad["errors"] == {"mean": 1} and bad["status"] == "mismatch"
    assert bad["stable_reads"] == good["stable_reads"]
    assert bad["compared_means"] == good["compared_means"]


@pytest.mark.parametrize(
    "change",
    [
        "device",
        "profile",
        "extra",
        "short",
        "too-long",
        "backwards",
        "stopped",
        "drift",
        "advance",
        "misplaced",
        "boolean",
        "missing",
        "jump",
    ],
)
def test_unusable_time_cannot_authorize_measurements(change):
    args = capture()
    meta = args[5]
    pairs = meta["bounds"]
    if change == "device":
        meta["device"] = "device,999"
    if change == "profile":
        meta["profile"] = "obsolete"
    if change == "extra":
        meta["mask"] = [True] * len(args[1])
    if change == "short":
        pairs.pop()
    if change == "too-long":
        pairs[43][1] += 15
    if change == "backwards":
        pairs[41], pairs[42] = pairs[42], pairs[41]
    if change == "stopped":
        pairs[19] = pairs[18].copy()
    if change == "drift":
        pairs[40:] = [[a + 70, b + 70] for a, b in pairs[40:]]
    if change == "advance":
        args[1][43]["clock"] -= 2
    if change == "misplaced":
        pairs[18][0] = timing.DAY
    if change == "boolean":
        pairs[18][0] = False
    if change == "missing":
        pairs[42] = []
    if change == "jump":
        pairs[43][0] -= 1
        pairs[43][1] -= 2
        pairs[44] = [8639999, 8639999]
    with pytest.raises(ValueError):
        timing.compare(*args)


@pytest.mark.parametrize(
    "change", ["none", "property", "index", "type", "device", "wildcard", "extra"]
)
def test_exact_bacnet_time_property_required(change):
    value = Time((20, 31, 11, 255 if change == "wildcard" else 78))
    attr = ReadAccessResultElement(
        propertyIdentifier=56 if change == "property" else 57,
        readResult=ReadAccessResultElementChoice(
            propertyValue=Any(Real(10) if change == "type" else value)
        ),
    )
    if change == "index":
        attr.propertyArrayIndex = 0
    raw = ReadAccessResult(
        objectIdentifier="device,10" if change == "device" else DEVICE,
        listOfResults=[attr, attr] if change == "extra" else [attr],
    )
    if change == "none":
        assert timing._stamp(raw, DEVICE) == ((20 * 60 + 31) * 60 + 11) * 100 + 78
    else:
        with pytest.raises(ValueError):
            timing._stamp(raw, DEVICE)


@pytest.mark.parametrize("mode", ["airflow-30", "clock-30"])
def test_adjusted_countdown_replays_all_registers_after_a_bounded_phase_shift(mode):
    data = clock_capture() if mode == "clock-30" else indication_capture(lambda _: 40.0)
    rows, calibration, evidence = data[1], data[4], data[5]
    # Independent host and device clocks both show a pause. The sampling
    # countdown drifts across a fractional second. Never move the values.
    for i, row in enumerate(rows):
        if i < 30:
            continue
        row["requested"] += 0.8
        row["received"] += 0.8
        stamps = evidence["bounds"][i + len(calibration)]
        stamps[:] = [(value + 80) % timing.DAY for value in stamps]
    original = copy.deepcopy(data)
    with pytest.raises(ValueError, match="common countdown origin"):
        cadence.validate(calibration, rows, controller_time=True)
    result = timing.compare(*data)
    assert result["status"] == "matched", result
    assert not result["errors"]
    assert result["register_positions"] == 30
    assert data == original
    # Force an incorrect lockout decision, not merely two different
    # numerical means on the same side of the configurable threshold.
    for row in rows[-60:]:
        row["mean"] = 0 if mode == "airflow-30" else row["mean"] + 90
    assert timing.compare(*data)["status"] == "mismatch"


def test_host_countdown_bound_is_cumulative_and_only_for_stamped_profiles():
    with pytest.raises(ValueError, match="controller time"):
        cadence.Cadence(bounded_countdown=True)
    plan = cadence.Cadence(controller_time=True, bounded_countdown=True)
    for at in range(7):
        plan.add(dict(requested=at, received=at, clock=10, closing_clock=10))
    with pytest.raises(ValueError, match="common countdown origin"):
        plan.add(dict(requested=6.01, received=6.01, clock=10, closing_clock=10))
    ordinary = cadence.Cadence(controller_time=True)
    ordinary.add(dict(requested=0, received=0, clock=10, closing_clock=10))
    with pytest.raises(ValueError, match="common countdown origin"):
        ordinary.add(dict(requested=1.01, received=1.01, clock=10, closing_clock=10))
