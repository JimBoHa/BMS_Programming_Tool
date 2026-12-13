"""Adverse timing, missed network reads and explicitly addressed history."""

import pytest
from bms_tool import native_window_registers as reg
from bms_tool.native_window_evidence import compare_trace

from .test_native_window_evidence import series


def history(mode="airflow-30", seconds=170, skip=4):
    # One missed phase in four. No sequence of 30 direct readings can pass.
    # Shift the missing phase between minutes so each phase is observed later.
    data = series(mode, seconds)
    selectors = {k: [k, 85] for k in data[0] if k not in {"requested", "received"}}
    cells = [] if mode == "airflow-edge" else [f"reg-{i}" for i in range(30)]
    records = []
    previous = None
    for source in data:
        now = int(source["requested"])
        if (now + now // 60) % skip == skip - 1:
            continue
        row = dict(source)
        lookup = reg.request(selectors, cells, previous)
        for key, (oid, attr) in lookup.items():
            if oid not in cells:
                continue
            assert attr == 85
            index = cells.index(oid)
            written = now - (index + now) % 30
            if written < 0:
                # The diagnostic has already run through a complete warm-up.
                row[key] = float(
                    (1 - written) % 60 if mode == "clock-30" else 2 + ((written - 1) * 19) % 157
                )
            else:
                row[key] = data[2 * written]["sample"]
        records.append(row)
        previous = source["closing_clock"]
    return records, selectors, cells


@pytest.mark.parametrize("mode", ["airflow-edge", "clock-30", "airflow-30"])
def test_slow_links_observe_real_rolling_registers(mode):
    rows, selectors, cells = history(mode)
    actual = reg.compare(mode, rows, selectors, cells)
    assert actual["status"] == "matched", actual
    assert actual["clock_positions"] == 60
    if mode != "airflow-edge":
        assert actual["register_positions"] == 30
        assert actual["additional_retained_seconds"] >= 20
        assert actual["compared_means"] >= 10
    if mode == "airflow-30":
        direct = [{k: v for k, v in r.items() if not k.startswith("slot_")} for r in rows]
        assert compare_trace(mode, direct)["compared_means"] == 0


@pytest.mark.parametrize(
    "op,error",
    [
        ("alter_slot", "register_changed"),
        ("mean", "mean"),
        ("track", "input_track"),
        ("parity", "phase_or_parity"),
        ("held", "held_track"),
        ("sampling_gap", "observation_interruption"),
        ("clock_drift", "inconsistent_time_origin"),
    ],
)
def test_reject_one_bad_observation(op, error):
    rows, s, c = history()
    if op == "alter_slot":
        key = "slot_" + str(int(rows[77]["phase"]) % 30)
        rows[77][key] += 2
    if op == "mean":
        rows[151]["mean"] -= 1
    if op == "track":
        row = rows[88]
        row["odd_track" if row["odd"] else "even_track"] += 1
    if op == "parity":
        rows[13]["odd"] = not rows[13]["odd"]
    if op == "held":
        rows[111]["sample"] += 1
    if op == "clock_drift":
        for i, v in enumerate(rows):
            v["requested"] += i * 0.01
            v["received"] += i * 0.01
    if op == "sampling_gap":
        # Use a gap of exactly 60 seconds so the indicated selectors still match.
        rows, s, c = history(seconds=260, skip=500)
        del rows[40:160]
    result = reg.compare("airflow-30", rows, s, c)
    assert result["status"] == "mismatch" and error in result["errors"], result


def test_evidence_rejects_missing_and_unidentified_slots_and_unusable_time():
    rows, s, c = history(seconds=38)
    assert reg.compare("airflow-30", rows, s, c)["status"] == "inconclusive"
    for key, replace in [("slot_14", 3), ("received", float("nan")), ("clock", 10.5)]:
        with pytest.raises(ValueError):
            reg.compare("airflow-30", [{**rows[0], key: replace}, *rows[1:]], s, c)
    with pytest.raises(ValueError):
        reg.compare("airflow-30", rows, s, c[:-1])
    with pytest.raises(ValueError):
        reg.compare("airflow-30", rows[:1] * (reg.MAX_REQUESTS + 1), s, c)


def test_no_inferred_mean_without_observed_samples():
    rows, s, c = history(seconds=168, skip=500)
    # Keep one valid read per eight seconds. All intervening reads take
    # longer than a clock step. The preceding address happens to be known
    # for each next request, but no 30-sample window is complete.
    reduced = []
    for i, row in enumerate(rows[::2]):
        data = {k: v for k, v in row.items() if not k.startswith("slot_")}
        data["requested"] = float(i)
        data["received"] = float(i) + (0.3 if i % 8 == 0 else 1.0)
        if reduced:
            lookup = reg.request(s, c, reduced[-1]["closing_clock"])
            for key in lookup:
                if key.startswith("slot_"):
                    when = i - (int(key[5:]) + i) % 30
                    data[key] = rows[2 * when]["sample"] if when >= 0 else 0.0
        reduced.append(data)
    actual = reg.compare("airflow-30", reduced, s, c)
    assert actual["status"] == "inconclusive" and actual["compared_means"] == 0, actual


def test_prevent_address_substitution():
    keys = ("phase", "mean", "even_track", "odd_track", "sample", "odd")
    original = [f"register-{n}" for n in range(30)]
    graph = {
        "window_probe": {
            "mode": "clock-30",
            **dict(zip(keys, keys, strict=True)),
            "samples": original,
        },
        "clock_witness": "clock",
        "added_objects": ["clock", *keys, *original],
    }
    assert reg.slots(graph) == original
    for entry in ["other", "mean", original[0]]:
        graph["window_probe"]["samples"] = [*original[:-1], entry]
        with pytest.raises(ValueError, match="distinct"):
            reg.slots(graph)


def test_replay_uses_last_closing_clock_even_when_the_opening_read_straddles():
    rows, s, c = history("clock-30", skip=500)
    # A boundary inside the existing bracket is possible only if its timestamp
    # overlaps the change. Preserve the closing phase and do not credit this read.
    rows[0]["clock"] = 1
    rows[0]["requested"] = 0
    result = reg.compare("clock-30", rows, s, c)
    assert result["excluded_reads"] == 1 and result["status"] == "matched", result


def test_known_signal_disagrees_with_exact_register():
    rows, s, c = history("clock-30")
    last = rows[-1]
    name = next(k for k in last if k.startswith("slot_"))
    last[name] += 1
    result = reg.compare("clock-30", rows, s, c)
    assert result["errors"]["clock_register"] == 1
    assert result["status"] == "mismatch"


def test_stationary_flow_cannot_qualify_even_with_exact_registers_and_mean():
    rows, s, c = history()
    for row in rows:
        for key in row:
            if key.startswith("slot_") or key in (
                "flow",
                "sample",
                "even_track",
                "odd_track",
                "mean",
            ):
                row[key] = 1.0
    result = reg.compare("airflow-30", rows, s, c)
    assert result["compared_means"] > 10 and result["status"] == "inconclusive"
    assert result["distinct_samples"] == 1


def late_registers(tick):
    """Omit two readings. The first poll after the gap cannot see the last missed slot."""
    source = series("airflow-30", 130)
    selectors = {k: [k, 85] for k in source[0] if k not in {"requested", "received"}}
    cells = [f"reg-{i}" for i in range(30)]
    rows = []
    for i, sample in enumerate(source):
        now = i // 2
        if now in (tick - 2, tick - 1):
            continue
        row = dict(sample)
        if rows:
            # The first poll after the gap addresses tick - 5 through tick - 2.
            # The next poll addresses tick - 1 as well.
            previous = int(rows[-1]["closing_clock"])
            for offset in (2, 1, 0, -1):
                slot = (previous + offset) % 30
                written = now - (slot + now) % 30
                row[f"slot_{slot}"] = source[2 * written]["sample"] if written >= 0 else 0.0
        rows.append(row)
    return rows, selectors, cells, 2 * (tick - 2), source[2 * (tick - 1)]["mean"]


@pytest.mark.parametrize("tick", [38, 61, 95])
def test_later_register_exposes_a_stale_mean_at_an_earlier_poll(tick):
    rows, selectors, cells, index, stale = late_registers(tick)
    frames = [True] * len(rows)

    def replay():
        return reg.compare(
            "airflow-30", rows, selectors, cells, device_frames=frames, centered=True
        )

    good = replay()
    assert good["status"] == "matched", good
    # Only the first of two polls in this second reports the old mean.
    current = rows[index]["mean"]
    assert rows[index + 1]["mean"] == current != stale
    rows[index]["mean"] = stale
    bad = replay()
    assert bad["status"] == "mismatch", bad
    assert bad["errors"] == {"recovered_mean": 1}
    assert bad["maximum_mean_error"] == pytest.approx(abs(current - stale))
    assert bad["compared_means"] == good["compared_means"]
    frames[index] = False
    assert replay()["status"] == "matched"
