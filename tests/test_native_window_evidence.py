"""Prove operation separately from successful installation of the diagnostic."""

import gc
import math
from types import MethodType, SimpleNamespace

import pytest
from bacpypes3.apdu import ReadPropertyACK, ReadPropertyMultipleACK
from bacpypes3.basetypes import (
    DateTime,
    ReadAccessResult,
    ReadAccessResultElement,
    ReadAccessResultElementChoice,
    TimeStamp,
)
from bacpypes3.constructeddata import Any
from bacpypes3.primitivedata import Date, Enumerated, Real, Time
from bms_tool import native_window_log as history
from bms_tool import native_window_observation as observe
from bms_tool.moi_identity import seal
from bms_tool.native_inline_monitor import compile_monitor
from bms_tool.native_inline_monitor_transfer import ClockMonitorReview, MonitorApply, review
from bms_tool.native_window_evidence import compare_trace

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_monitor import observation_peer
from .test_native_inline_register import station
from .test_native_observation_file import lose_file_reply
from .test_native_window_observation import collect_before_restore, install_budget_peer


def series(mode, seconds=95):
    def flow(second):
        return float((-second) % 60 if mode == "clock-30" else 2 + (second * 19) % 157)

    result = []
    for sec in range(seconds):
        phase = (-sec) % 60
        for portion in (0.1, 0.6):
            stamp = sec + portion
            row = {
                "requested": stamp,
                "received": stamp + 0.2,
                "clock": phase or 60,
                "closing_clock": phase or 60,
                "phase": phase,
                "odd": bool(sec % 2),
                "even_track": flow(sec - sec % 2),
                "odd_track": flow(sec - 1 + sec % 2),
                "sample": flow(sec - 1),
            }
            if mode != "clock-30":
                row["flow"] = flow(sec)
            if mode != "airflow-edge":
                row["mean"] = sum(flow(s) for s in range(sec - 30, sec)) / 30
            result.append(row)
    return result


@pytest.mark.parametrize("mode", ["airflow-edge", "clock-30", "airflow-30"])
def test_repeated_executions_and_read_spanning_a_transition(mode):
    rows = series(mode)
    rows[16].update(closing_clock=rows[18]["clock"], sample=-50)
    report = compare_trace(mode, rows)
    assert report["status"] == "matched" and report["errors"] == {}
    assert report["excluded_reads"] == 1
    assert report["clock_positions"] == 60 and report["same_second_pairs"] == 94
    assert report["compared_means"] == {"clock-30": 189, "airflow-edge": 0, "airflow-30": 132}[mode]
    assert not report["controls_outputs"] and not report["physical_operation_verified"]


@pytest.mark.parametrize(
    ("value", "change", "error"),
    [
        ("mean", 0.7, "mean"),
        ("sample", 14, "held_track"),
        ("phase", 1, "phase_or_parity"),
        ("odd", 1, "phase_or_parity"),
        ("flow", 23, "input_track"),
    ],
)
def test_reject_bad_data_on_a_single_second(value, change, error):
    rows = series("airflow-30")
    rows[124][value] += change
    result = compare_trace("airflow-30", rows)
    assert result["status"] == "mismatch" and result["errors"][error] == 1


def test_unrelated_input_or_stationary_readings_do_not_prove_airflow():
    rows = series("airflow-edge")
    for row in rows:
        active = "odd_track" if row["odd"] else "even_track"
        row["flow"] = row[active] = row["flow"] + 500
    assert compare_trace("airflow-edge", rows)["status"] == "inconclusive"
    for row in rows:
        row["flow"] = row["odd_track"] = row["even_track"] = row["sample"] = 45
    assert compare_trace("airflow-edge", rows)["status"] == "inconclusive"


def test_gap_drops_incomplete_windows_and_stalled_clock_is_rejected():
    rows = series("airflow-30")
    rows = [v for i, v in enumerate(rows) if i // 2 % 22 != 17]
    # Repeated comparisons cannot substitute for missed seconds in the independent mean.
    result = compare_trace("airflow-30", rows)
    assert result["compared_means"] == 0 and result["status"] == "inconclusive"
    rows = series("clock-30")
    for i in range(52, 58):
        rows[i] = {**rows[50], "requested": rows[i]["requested"], "received": rows[i]["received"]}
    assert "elapsed_total" in compare_trace("clock-30", rows)["errors"]


def test_invalid_order_and_nonfinite_readings():
    rows = series("clock-30")
    for key, value in [("mean", math.nan), ("clock", math.inf), ("requested", 0)]:
        changed = rows.copy()
        changed[7] = {**rows[7], key: value}
        with pytest.raises(ValueError, match="Invalid sample"):
            compare_trace("clock-30", changed)


def timed_items(request, now):
    """An authored controller returns its own clock on both sides of the data."""
    items = request.listOfReadAccessSpecs
    if int(items[0].listOfPropertyReferences[0].propertyIdentifier) != 57:
        return items, None
    assert items[0].objectIdentifier == items[-1].objectIdentifier
    assert str(items[0].objectIdentifier).startswith("device,")
    for item in (items[0], items[-1]):
        assert [int(r.propertyIdentifier) for r in item.listOfPropertyReferences] == [57]
    sec, fraction = divmod(int(now * 100), 100)
    value = Time((11, sec // 60, sec % 60, fraction))
    stamp = ReadAccessResult(
        objectIdentifier=items[0].objectIdentifier,
        listOfResults=[
            ReadAccessResultElement(
                propertyIdentifier=57,
                readResult=ReadAccessResultElementChoice(propertyValue=Any(value)),
            )
        ],
    )
    return items[1:-1], stamp


def timed_peer(peer, selectors, monkeypatch, *, mode="airflow-edge", registers=()):
    before = peer.do_ReadPropertyRequest
    tick = SimpleNamespace(now=0.0, restarted=False, quality=0, invalid_parity=False, polls=0)
    # Cover the normal trace, a full repeat after a lost reply, and a restart.
    values = series(mode, 330)

    async def read(self, request):
        if str(request.propertyIdentifier) != "last-restore-time":
            return await before(request)
        value = TimeStamp(
            dateTime=DateTime(
                date=Date("2020-01-03"),
                time=Time("03:06:01" if tick.restarted and tick.polls else "03:04:05"),
            )
        )
        await self.response(
            ReadPropertyACK(
                context=request,
                objectIdentifier=request.objectIdentifier,
                propertyIdentifier=request.propertyIdentifier,
                propertyValue=Any(value),
            )
        )

    async def multiple(self, request):
        second = int(tick.now)
        row = dict(values[2 * second])
        tick.polls += 1
        results = []
        selected = dict(selectors)
        items, stamp = timed_items(request, tick.now)
        if len(items) == 2:
            selected = {k: selectors[k] for k in ("clock", "closing_clock")}
        elif registers:
            last = selected.pop("closing_clock")
            for access in items[len(selected) : -1]:
                key = str(access.objectIdentifier)
                index = registers.index(key)
                # Derive the active sample by clock time, independently of the
                # client's selection algorithm and previous request.
                when = second - (index + second) % 30 - 1
                row[key] = (-when) % 60 if mode == "clock-30" else 2 + (when * 19) % 157
                selected[key] = [key, 85]
            selected["closing_clock"] = last
        for (key, (oid, _)), access in zip(selected.items(), items, strict=True):
            assert str(access.objectIdentifier) == oid
            assert [int(p.propertyIdentifier) for p in access.listOfPropertyReferences] == [85, 103]
            value = (
                Enumerated(2 if tick.invalid_parity else int(row[key]))
                if key == "odd"
                else Real(row[key])
            )
            entries = [
                ReadAccessResultElement(
                    propertyIdentifier=pid,
                    readResult=ReadAccessResultElementChoice(propertyValue=Any(v)),
                )
                for pid, v in ((85, value), (103, Enumerated(tick.quality)))
            ]
            results.append(
                ReadAccessResult(objectIdentifier=access.objectIdentifier, listOfResults=entries)
            )
        if len(items) == 2:
            assert results[0].objectIdentifier == results[1].objectIdentifier
            results[0].listOfResults.extend(results[1].listOfResults)
            results.pop()
        if stamp is not None:
            results = [stamp, *results, stamp]
        await self.response(
            ReadPropertyMultipleACK(context=request, listOfReadAccessResults=results)
        )

    async def pause(seconds):
        tick.now += seconds

    monkeypatch.setattr(peer, "do_ReadPropertyRequest", MethodType(read, peer))
    monkeypatch.setattr(peer, "do_ReadPropertyMultipleRequest", MethodType(multiple, peer))
    monkeypatch.setattr(observe, "time", SimpleNamespace(monotonic=lambda: tick.now))
    monkeypatch.setattr(observe, "asyncio", SimpleNamespace(sleep=pause))
    return tick


async def test_verified_udp_receipt_traces_real_datagrams_and_preserves_original_result(
    native_link, monkeypatch
):
    peer, _, _, service, target = native_link
    observation_peer(peer, "", first_instance=2020, allocated_count=132)
    install_budget_peer(peer)
    collect_before_restore(service, monkeypatch)
    peer.files = station()
    original = peer.files[3]
    expected, graph = compile_monitor(peer.files, 2020, window_probe="airflow-edge")
    peer.decode_image(expected)
    cap = await service.capture(**target, operation_id="timed-trace-original")
    plan = await review(
        service,
        ClockMonitorReview(
            **target,
            operation_id="review-timed-monitor",
            first_instance=2020,
            capture_id=cap["id"],
            snapshot_sha256=cap["snapshot_evidence_sha256"],
            window_probe="airflow-edge",
        ),
    )
    receipt = await service.apply_reviewed(
        MonitorApply(
            operation_id="apply-timed-monitor",
            token=plan["token"],
            review_sha256=plan["review_sha256"],
            monitor_confirmed=True,
            application_transfer_confirmed=True,
        ),
        default_edit=False,
        inline_kind="inline-monitor",
    )
    assert not receipt["pending"] and receipt["result"]["status"] == "verified"
    options = observe.ObserveWindow(
        **target, receipt_id=receipt["intent"]["id"], operation_id="trace-running-window"
    )
    mark = len(peer.events)
    clock = timed_peer(peer, observe.selection(graph), monkeypatch)
    gc.collect()
    proof = await observe.observe(service, options)
    expected = observe.selection(graph)
    assert history.latest(service.storage, receipt["intent"], expected) == proof
    with pytest.raises(ValueError, match="inconsistent"):
        history.latest(service.storage, receipt["intent"], {**expected, "clock": ["wrong", 85]})
    with pytest.raises(ValueError, match="inconsistent"):
        history.latest(service.storage, {**receipt["intent"], "target": {}}, expected)
    assert proof.pop("evidence_sha256") == seal(proof)
    assert proof["comparison"]["status"] == "matched"
    assert proof["read_only"] and not proof["authorizes_transfer"]
    assert "file_read_recovery" not in proof
    normal = peer.do_AtomicReadFileRequest
    missing = []

    async def one_miss(packet):
        if not missing and packet.accessMethod.streamAccess.fileStartPosition > 0:
            missing.append(packet.apduInvokeID)
            return await lose_file_reply(peer, monkeypatch, normal, packet)
        return await normal(packet)

    clock.polls = 0
    with monkeypatch.context() as special:
        special.setattr(peer, "do_AtomicReadFileRequest", one_miss)
        # Collect the preceding trace outside the peer's 100 ms UDP exchanges.
        gc.collect()
        retried = await observe.observe(
            service,
            options.model_copy(
                update={
                    "operation_id": "observe-one-lost-file-read",
                    "recover_missing_file_reply": True,
                }
            ),
        )
    (event,) = retried["file_read_recovery"]
    assert not peer.asap.serverTransactions
    assert event["verified"] and missing == [event["original_invoke_id"]]
    assert event["offset"] > 0 and event["file"] == 3
    assert retried["comparison"]["status"] == "matched"
    assert history.latest(service.storage, receipt["intent"], expected) == retried
    clock.polls = 0
    assert service.storage.receipt(options.receipt_id)["result"] == receipt["result"]
    with pytest.raises(ValueError, match="original target"):
        await observe.observe(service, options.model_copy(update={"device": "device,4000"}))
    clock.quality = 1
    gc.collect()
    with pytest.raises(ValueError, match="unreliable"):
        await observe.observe(service, options)
    with pytest.raises(ValueError, match="complete observation"):
        history.latest(service.storage, receipt["intent"], expected)
    clock.quality, clock.invalid_parity = 0, True
    with pytest.raises(ValueError, match="odd-second"):
        await observe.observe(service, options)
    clock.invalid_parity, clock.restarted, clock.polls = False, True, 0
    with pytest.raises(ValueError, match="restarted"):
        await observe.observe(service, options)
    peer.files[3] = original
    with pytest.raises(ValueError, match="no longer matches"):
        await observe.observe(service, options)
    assert all(isinstance(e, tuple) and e[0] == "read" for e in peer.events[mark:])
