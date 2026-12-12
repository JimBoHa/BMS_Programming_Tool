"""Independent checks of the running, output-free completed-second monitor."""

import math
from collections import Counter, deque


def compare_trace(mode, rows):
    """Check values against elapsed time and the last thirty completed observations.

    A read straddling a countdown transition cannot identify one stable sample.
    Gaps discard the independent history. Never fill gaps or average duplicate
    scans, and never count an unchanged input as evidence of a working track.
    """
    if mode not in ("airflow-edge", "clock-30", "airflow-30"):
        raise ValueError("Select a completed-second observation.")
    errors = Counter()
    history = deque(maxlen=30)
    stable = distinct = advances = wraps = comparisons = repeats = adjacent = matched = 0
    prior = start = None
    clocks, samples, inputs, matches = set(), set(), set(), set()
    previous_end = -1
    maximum_error = 0.0
    for row in rows:
        a, b = row["requested"], row["received"]
        if not all(math.isfinite(v) for v in row.values()) or not 0 <= a <= b or a < previous_end:
            raise ValueError("Invalid sample value or observation time.")
        previous_end = b
        if row["clock"] != row["closing_clock"] or b - a >= 1:
            continue
        stable += 1
        clock = row["clock"]
        if not (0 <= clock <= 60 and int(clock) == clock):
            errors["countdown_range"] += 1
            continue
        phase = int(clock) % 60
        clocks.add(phase)
        if start is None:
            start = row
        step = None
        if prior is not None:
            previous = int(prior["clock"]) % 60
            step = (previous - phase) % 60
            if (
                a - prior["received"] - 1 > step
                or step > b - prior["requested"] + 1
                or a - prior["received"] > 2.5
            ):
                errors["elapsed_step"] += 1
            advances += step
            if not a - start["received"] - 1 <= advances <= b - start["requested"] + 1:
                errors["elapsed_total"] += 1
            if step == 1 and phase == 59:
                wraps += 1
        sample = row["sample"]
        samples.add(sample)
        odd = bool(phase % 2)
        if row["phase"] != phase or row["odd"] != odd:
            errors["phase_or_parity"] += 1
        active, held = ("odd_track", "even_track") if odd else ("even_track", "odd_track")
        signal = phase if mode == "clock-30" else row["flow"]
        inputs.add(signal)
        if row[active] != signal:
            errors["input_track"] += 1
        if sample != row[held]:
            errors["held_track"] += 1
        if step == 0:
            repeats += 1
            if prior["sample"] != sample:
                errors["moving_held_sample"] += 1
        else:
            if step != 1:
                history.clear()
            elif mode != "clock-30":
                adjacent += 1
                matched += sample == prior["flow"]
                if sample == prior["flow"]:
                    matches.add(sample)
            distinct += 1
            history.append(sample)
        prior = row
        expected = None
        if mode == "clock-30":
            if sample != (phase + 1) % 60:
                errors["completed_second"] += 1
            expected = math.fsum((phase + i) % 60 for i in range(1, 31)) / 30
        elif mode == "airflow-30" and len(history) == 30:
            expected = math.fsum(history) / 30
        if expected is not None:
            comparisons += 1
            delta = abs(row["mean"] - expected)
            maximum_error = max(delta, maximum_error)
            if not math.isclose(row["mean"], expected, rel_tol=2e-6, abs_tol=1e-4):
                errors["mean"] += 1
    sufficient = (
        len(clocks) == 60
        and advances >= 60
        and wraps > 0
        and repeats > 0
        and len(samples) > 1
        and len(inputs) > 1
        and (mode == "clock-30" or len(matches) > 1)
        and (mode == "airflow-edge" or comparisons >= 10)
    )
    return {
        "mode": mode,
        "status": "mismatch" if errors else "matched" if sufficient else "inconclusive",
        "errors": dict(errors),
        "stable_reads": stable,
        "excluded_reads": len(rows) - stable,
        "observed_seconds": distinct,
        "clock_positions": len(clocks),
        "countdown_advance": advances,
        "rollovers": wraps,
        "same_second_pairs": repeats,
        "distinct_samples": len(samples),
        "distinct_inputs": len(inputs),
        "compared_means": comparisons,
        "maximum_mean_error": maximum_error if comparisons else None,
        "adjacent_airflow_pairs": adjacent,
        "equal_last_observed_flow": matched,
        "distinct_matching_flows": len(matches),
        "controls_outputs": False,
        "physical_operation_verified": False,
    }
