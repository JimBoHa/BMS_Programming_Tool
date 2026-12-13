"""Controller timestamp verification with independently authored clock and sample data."""

import copy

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

from .test_native_window_registers import history

DEVICE = "device,12"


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
