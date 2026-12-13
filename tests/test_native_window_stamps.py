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
from bms_tool import native_window_cadence as cadence
from bms_tool import native_window_stamps as timing
from bms_tool.native_window_registers import MAX_REQUESTS, MAX_SECONDS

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
