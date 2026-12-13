"""Exercise clock-only alignment, blind measurements and replay rejection."""

import math
from itertools import pairwise
from types import SimpleNamespace

import pytest
from bacpypes3.basetypes import (
    ReadAccessResult,
    ReadAccessResultElement,
    ReadAccessResultElementChoice,
)
from bacpypes3.constructeddata import Any
from bacpypes3.primitivedata import Enumerated, Real
from bms_tool import native_window_cadence as cadence
from bms_tool import native_window_observation as sampler
from bms_tool import native_window_registers as retained

from .test_native_window_evidence import series


async def record(monkeypatch, mode="clock-30", *, corrupt=False, latency=0.18, phase=0.37):
    tick = SimpleNamespace(now=0.0, last=None, requests=[])
    data = series(mode, 500)
    signals = {k: [k, 85] for k in data[0] if k not in ("requested", "received")}
    slots = [] if mode == "airflow-edge" else [f"stored-{n}" for n in range(30)]

    async def pause(delay):
        tick.now += delay

    async def sample(native, session, graph):
        if tick.last is not None:
            assert tick.now - tick.last >= cadence.PAUSE - 1e-9
        keys = graph["selectors"]
        tick.requests.append(keys)
        stamp = tick.now + phase
        sec = math.floor(stamp)
        values = data[2 * sec].copy()
        # At the leading edge only the clock has advanced.
        if sec and stamp - sec < 0.09 and "mean" in values:
            values["mean"] = data[2 * (sec - 1)]["mean"]
        if corrupt and len(tick.requests) == cadence.CALIBRATION + 8:
            values["mean"] += 1
        for name, (oid, _) in keys.items():
            if oid in slots:
                written = sec - (slots.index(oid) + sec) % 30
                values[name] = data[2 * written]["sample"]
        if isinstance(latency, tuple):
            tick.now += latency[(len(tick.requests) - 1) % len(latency)]
        else:
            tick.now += latency
        tick.last = tick.now
        return {k: values[k] for k in keys}

    monkeypatch.setattr(sampler, "time", SimpleNamespace(monotonic=lambda: tick.now))
    monkeypatch.setattr(sampler, "asyncio", SimpleNamespace(sleep=pause))
    monkeypatch.setattr(sampler.activation, "sample", sample)
    calibration = []
    rows = await sampler.trace_registers(None, None, mode, signals, slots, calibration=calibration)
    assert len(tick.requests) == len(calibration) + len(rows) <= retained.MAX_REQUESTS
    assert all(list(c) == ["clock", "closing_clock"] for c in tick.requests[: cadence.CALIBRATION])
    assert tick.requests[cadence.CALIBRATION] == signals
    assert all(r["requested"] < retained.MAX_SECONDS for r in rows)
    return calibration, rows, retained.compare(mode, rows, signals, slots)


@pytest.mark.parametrize("mode", ["clock-30", "airflow-30", "airflow-edge"])
async def test_aligned_reads_retain_the_full_comparison(monkeypatch, mode):
    calibration, rows, comparison = await record(monkeypatch, mode)
    assert comparison["status"] == "matched", comparison
    assert comparison["clock_positions"] == 60 and comparison["same_second_pairs"] >= 1
    assert comparison["stable_reads"] == len(rows)
    assert len(calibration) == cadence.CALIBRATION
    if mode != "airflow-edge":
        assert comparison["register_positions"] == 30
        assert comparison["compared_means"] >= 10


@pytest.mark.parametrize("mode", ["clock-30", "airflow-30", "airflow-edge"])
async def test_moderate_delay_gets_a_real_independent_pair(monkeypatch, mode):
    _, rows, result = await record(monkeypatch, mode, latency=0.44)
    assert result["status"] == "matched" and result["same_second_pairs"] == 1
    first, second = rows[:2]
    assert first["clock"] == first["closing_clock"] == second["clock"] == second["closing_clock"]
    assert second["requested"] >= first["received"] + cadence.PAUSE - 1e-9
    assert first["sample"] == second["sample"]
    if mode != "airflow-edge":
        assert first["mean"] == second["mean"]


async def test_one_wrong_value_fails_and_is_not_retimed(monkeypatch):
    alignment, readings, result = await record(monkeypatch, corrupt=True)
    assert result["status"] == "mismatch" and result["errors"] == {"mean": 1}
    good, normal, _ = await record(monkeypatch)
    assert good == alignment
    assert [x["requested"] for x in normal[: len(readings)]] == [r["requested"] for r in readings]


async def test_slow_route_cannot_invent_a_same_second_pair(monkeypatch):
    _, _, result = await record(monkeypatch, latency=0.52)
    assert result["clock_positions"] == 60 and result["same_second_pairs"] == 0
    assert result["status"] == "inconclusive"


@pytest.mark.parametrize("phase", [0.01, 0.37, 0.67])
@pytest.mark.parametrize("mode", ["clock-30", "airflow-30", "airflow-edge"])
async def test_variable_delay_finds_a_pair_and_all_positions(monkeypatch, phase, mode):
    delays = (0.66, 0.70, 1.06, 0.655, 0.61, 0.66, 0.66, 0.67)
    calibration, rows, result = await record(monkeypatch, mode, phase=phase, latency=delays)
    cadence.validate(calibration, rows)
    assert result["status"] == "matched" and not result["errors"]
    assert result["clock_positions"] == 60 and result["same_second_pairs"] > 0
    assert result["excluded_reads"] > 0
    assert result["stable_reads"] + result["excluded_reads"] == len(rows)
    assert any(
        first["clock"] == first["closing_clock"] == second["clock"] == second["closing_clock"]
        and first["received"] <= second["requested"] - cadence.PAUSE + 1e-9
        and first["received"] - first["requested"] < 1
        and second["received"] - second["requested"] < 1
        for first, second in pairwise(rows)
    )


async def test_clock_coverage_does_not_substitute_for_a_second_poll(monkeypatch):
    delays = (0.93, 1.05, 1.17, 0.99, 1.01)
    calibration, rows, result = await record(monkeypatch, latency=delays)
    cadence.validate(calibration, rows)
    assert result["clock_positions"] == 60
    assert result["same_second_pairs"] == 0
    assert result["status"] == "inconclusive"


async def test_adapting_request_times_cannot_hide_a_bad_mean(monkeypatch):
    cal, rows, result = await record(monkeypatch, latency=0.63, corrupt=True)
    assert result["status"] == "mismatch" and result["errors"] == {"mean": 1}
    good, clean, _ = await record(monkeypatch, latency=0.63)
    assert cal == good
    assert [r["requested"] for r in rows] == [r["requested"] for r in clean[: len(rows)]]


async def test_reject_missing_substituted_or_discontinuous_clocks(monkeypatch):
    calibration, rows, _ = await record(monkeypatch)
    with pytest.raises(ValueError, match="count"):
        cadence.validate(calibration[:-1], rows)
    with pytest.raises(ValueError, match="Only clock"):
        cadence.validate([{**calibration[0], "mean": 123}, *calibration[1:]], rows)
    with pytest.raises(ValueError, match="origin"):
        cadence.validate(calibration, [{**rows[0], "clock": (rows[0]["clock"] + 5) % 60}])
    with pytest.raises(ValueError, match="Interrupted"):
        cadence.validate(calibration, rows[8:])
    with pytest.raises(ValueError, match="Interrupted"):
        cadence.validate(calibration, [{**rows[0], "received": math.nan}])
    with pytest.raises(ValueError, match="count"):
        cadence.validate(calibration, rows * retained.MAX_REQUESTS)


@pytest.mark.parametrize(
    "change",
    ["none", "missing", "quality", "index", "attribute", "other", "differs", "not-clock"],
)
async def test_adjacent_combined_clock_reads_keep_two_distinct_results(change):
    obj = "analog-value,19"
    selectors = {"clock": [obj, 85], "closing_clock": [obj, 85]}
    values = [(85, Real(54)), (103, Enumerated(0)), (85, Real(53)), (103, Enumerated(0))]
    if change == "quality":
        values[-1] = 103, Enumerated(1)
    if change == "missing":
        values = values[:2]
    if change == "attribute":
        values[2] = 81, Real(53)
    if change == "differs":
        selectors["clock"] = ["analog-value,7", 85]
    if change == "not-clock":
        selectors = {"sample": [obj, 85], "mean": [obj, 85]}
    results = [
        ReadAccessResultElement(
            propertyIdentifier=prop,
            readResult=ReadAccessResultElementChoice(propertyValue=Any(value)),
        )
        for prop, value in values
    ]
    if change == "index":
        results[2].propertyArrayIndex = 4

    async def exchange(session, request, response):
        assert len(request.listOfReadAccessSpecs) == 2
        row = ReadAccessResult(
            objectIdentifier="analog-value,8" if change == "other" else obj,
            listOfResults=results,
        )
        return response(listOfReadAccessResults=[row])

    peer = SimpleNamespace(files=SimpleNamespace(exchange=exchange))
    request = sampler.activation.sample(peer, None, {"selectors": selectors})
    if change == "none":
        assert await request == {"clock": 54, "closing_clock": 53}
    else:
        with pytest.raises(ValueError, match="Incomplete|Missing identified|unreliable"):
            await request
