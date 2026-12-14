"""Inspect the monitor's retained samples when one network round trip can cost a second."""

import math
from collections import Counter

PROFILE = "native-register-readback/1"
MAX_REQUESTS = 480
MAX_SECONDS = 420
HOST_POLL_SECONDS = 2.5
STAMPED_POLL_SECONDS = 5.0
MAX_COUNTDOWN_HUNDREDTHS = 500
LOOKBACK = 4


def incompatible_origin(lower, upper, *, bounded_countdown):
    """Use the whole trace's bound, even after a controller clock realignment."""
    if bounded_countdown:
        return lower - upper > MAX_COUNTDOWN_HUNDREDTHS / 100
    return lower >= upper


def slots(graph):
    """Resolve the exact drawing at the service, never accept object addresses from a caller."""
    probe = graph["window_probe"]
    if probe["mode"] == "airflow-edge":
        return []
    registers = probe.get("samples", [])
    if (
        len(registers) != 30
        or len(set(registers)) != 30
        or not set(registers).issubset(graph["added_objects"])
        or set(registers).intersection(
            {
                graph["clock_witness"],
                *(probe[k] for k in ("phase", "mean", "even_track", "odd_track", "sample", "odd")),
            }
        )
    ):
        raise ValueError("The reviewed drawing lacks thirty distinct sample registers.")
    return registers


def request(selectors, registers, previous, *, centered=False):
    """Read four slots relative to the last closing countdown, before seeing any new values."""
    result = dict(selectors)
    witness = result.pop("closing_clock")
    if registers and previous is not None:
        # Two older slots can still hold missed samples when a reply straddled
        # a clock edge. Leave room for the next slot as well as the last one.
        first = -2 if centered else 0
        for offset in range(first, first + LOOKBACK):
            position = (int(previous) - offset) % 30
            result[f"slot_{position}"] = [registers[position], 85]
    result["closing_clock"] = witness
    return result


def countdown(value):
    if not math.isfinite(value) or not 0 <= value <= 60 or int(value) != value:
        raise ValueError("Invalid sampling countdown.")
    return int(value) % 60


def _airflow_mean(samples, second):
    if any(second - i not in samples for i in range(30)):
        return None
    return math.fsum(samples[second - i] for i in range(30)) / 30


def _agrees(reported, expected):
    return math.isclose(reported, expected, rel_tol=2e-6, abs_tol=1e-4)


def _indication(measured, reports, mistakes):
    """Compare the 30 CFM decisions, giving each completed second one vote."""
    low = high = false_high = false_low = differing = 0
    for second, values in reports.items():
        reference = _airflow_mean(measured, second)
        if reference is None:
            continue
        # All replies for the same second must agree on the decision. A
        # second poll cannot cancel a contradiction or inflate the denominator.
        differing += any(not _agrees(value, reference) for value in values)
        if reference < 30:
            low += 1
            if max(values) >= 30:
                false_high += 1
                if reference < 27:
                    mistakes["false_flow_above_lockout"] += 1
        else:
            high += 1
            false_low += min(values) < 30
    count = low + high
    agree = count - false_high - false_low
    if count >= 30 and 10 * agree < 9 * count:
        mistakes["airflow_decision_disagreement"] += 1
    return {
        "threshold_cfm": 30,
        "below": low,
        "at_or_above": high,
        "false_high": false_high,
        "false_low": false_low,
        "numeric_differences": differing,
        "comparisons": count,
        "agreements": agree,
        "agreement": agree / count if count else None,
    }


def compare(
    mode,
    rows,
    selectors,
    registers,
    *,
    device_frames=None,
    centered=False,
    indication=False,
    poll_gaps=(),
    bounded_countdown=False,
):
    """Require a consistent time origin and direct observations for every term in each mean.

    Every sample is keyed by a unique elapsed second, never just its register
    number. Only sub-second bracketed observations contribute measurements.
    Slower packets still witness clock progression and can disprove timing.
    """
    if mode not in ("airflow-edge", "clock-30", "airflow-30") or len(registers) != (
        0 if mode == "airflow-edge" else 30
    ):
        raise ValueError("Incorrect diagnostic register selection.")
    if centered and (not registers or device_frames is None):
        raise ValueError("Centered reads require 30 registers and controller timing.")
    if indication and (not centered or mode != "airflow-30"):
        raise ValueError("The airflow indication requires centered airflow observations.")
    if bounded_countdown and not (centered and (indication or mode == "clock-30")):
        raise ValueError("A bounded countdown requires centered controller time evidence.")
    if len(rows) > MAX_REQUESTS:
        raise ValueError("Too many observations.")
    if device_frames is not None and len(device_frames) != len(rows):
        raise ValueError("Incomplete set of controller time brackets.")
    measured, direct = {}, set()
    pending_means = []
    indications = {}
    phases, observed, inputs, matching, addresses, checks = set(), set(), set(), set(), set(), set()
    stable = advance = rollovers = repeats = pairs = equal = recovered = 0
    repeated_registers = register_reads = 0
    mistakes = Counter()
    lower, upper = -math.inf, math.inf
    last = last_end = prior = hint = None
    max_delta = 0.0
    for index, row in enumerate(rows):
        start, stop = row["requested"], row["received"]
        expected = request(selectors, registers, hint, centered=centered)
        expected_keys = set(expected) | {"requested", "received"}
        if (
            set(row) != expected_keys
            or any(not math.isfinite(value) for value in row.values())
            or not 0 <= start <= stop
            or start >= MAX_SECONDS
            or (last_end is not None and start < last_end)
        ):
            raise ValueError("Invalid sampling observations, timestamps or addressed registers.")
        if (
            last_end is not None and start - last_end > 2.5 and index not in poll_gaps
        ) or stop - start > (
            STAMPED_POLL_SECONDS if device_frames is not None else HOST_POLL_SECONDS
        ):
            mistakes["observation_interruption"] += 1
        last_end = stop
        phase = countdown(row["clock"])
        hint = countdown(row["closing_clock"])
        # A phase is somewhere in a one-second bin within [start, stop].
        # Intersect every bracket, including pooled reads that took >= 1 s.
        for position in (phase, hint):
            if last is not None:
                advance += (last - position) % 60
            last = position
            lower = max(lower, start - advance - 1)
            upper = min(upper, stop - advance)
        if incompatible_origin(lower, upper, bounded_countdown=bounded_countdown):
            mistakes["inconsistent_time_origin"] += 1
        # A device-timed read brackets the signals at their origin. Other
        # methods have only the host round trip to establish a short read.
        usable = stop - start < 1 if device_frames is None else device_frames[index]
        if row["clock"] != row["closing_clock"] or not usable:
            continue
        stable += 1
        phases.add(phase)
        odd = bool(phase % 2)
        if row["phase"] != phase or row["odd"] is not odd:
            mistakes["phase_or_parity"] += 1
        signal = phase if mode == "clock-30" else row["flow"]
        sample = row["sample"]
        if indication:
            if min(sample, row["flow"], row["mean"]) < 0:
                mistakes["negative_airflow"] += 1
            if advance >= 29:
                indications.setdefault(advance, []).append(row["mean"])
        observed.add(sample)
        inputs.add(signal)
        active, held = ("odd_track", "even_track") if odd else ("even_track", "odd_track")
        if row[active] != signal:
            mistakes["input_track"] += 1
        if row[held] != sample:
            mistakes["held_track"] += 1
        if prior is not None:
            tick, prior_input = prior
            if advance == tick:
                repeats += 1
            if advance == tick + 1:
                rollovers += phase == 59
                if mode != "clock-30":
                    pairs += 1
                    if sample == prior_input:
                        equal += 1
                        matching.add(sample)
        prior = advance, signal
        if advance in measured and measured[advance] != sample:
            mistakes["moving_held_sample"] += 1
        measured[advance] = sample
        direct.add(advance)
        if mode == "airflow-edge":
            continue
        for name, value in row.items():
            if not name.startswith("slot_"):
                continue
            address = int(name[5:])
            age = (address - phase) % 30
            when = advance - age
            if when < 0:
                continue
            register_reads += 1
            if indication and value < 0:
                mistakes["negative_airflow"] += 1
            addresses.add(address)
            if mode == "clock-30" and value != (phase + age + 1) % 60:
                mistakes["clock_register"] += 1
            if when in measured:
                repeated_registers += 1
                if value != measured[when]:
                    mistakes["register_changed"] += 1
            else:
                recovered += 1
                measured[when] = value
        if mode == "clock-30":
            if sample != (phase + 1) % 60:
                mistakes["completed_second"] += 1
            expected = math.fsum((phase + i) % 60 for i in range(1, 31)) / 30
        else:
            expected = _airflow_mean(measured, advance)
            if expected is None:
                # Keep both polls if the same second was read twice. A later
                # poll can fill a gap while reporting a different mean.
                if advance >= 29:
                    pending_means.append((advance, row["mean"]))
                continue
        checks.add(advance)
        delta = abs(row["mean"] - expected)
        max_delta = max(max_delta, delta)
        if not indication and not _agrees(row["mean"], expected):
            mistakes["mean"] += 1
    # A retained slot can complete an earlier window. Use that evidence to
    # reject contradictions without counting extra seconds toward qualification
    # or changing the comparison stored for an already valid observation.
    for second, reported in pending_means:
        expected = _airflow_mean(measured, second)
        if expected is not None and not _agrees(reported, expected):
            if not indication:
                mistakes["recovered_mean"] += 1
            max_delta = max(max_delta, abs(reported - expected))
    enough = (
        len(phases) == 60
        and advance >= 60
        and rollovers > 0
        and repeats > 0
        and len(observed) > 1
        and len(inputs) > 1
        and (mode == "clock-30" or len(matching) > 1)
        and (
            mode == "airflow-edge"
            or (len(checks) >= 10 and len(addresses) == 30 and repeated_registers >= 30)
        )
    )
    extra = {}
    if indication:
        result = _indication(measured, indications, mistakes)
        extra["airflow_indication"] = result
        # A steady source can establish its own operating condition. Retain
        # the variation counts so nobody infers a transition test from it.
        enough = (
            advance >= 60
            and len(direct) >= 30
            and len(addresses) == 30
            and repeated_registers >= 30
            and pairs >= 5
            and equal >= 2
            and result["comparisons"] >= 30
        )
    return {
        **extra,
        "mode": mode,
        "status": "mismatch" if mistakes else "matched" if enough else "inconclusive",
        "errors": dict(mistakes),
        "stable_reads": stable,
        "excluded_reads": len(rows) - stable,
        "observed_seconds": len(direct),
        "clock_positions": len(phases),
        "countdown_advance": advance,
        "rollovers": rollovers,
        "same_second_pairs": repeats,
        "distinct_samples": len(observed),
        "distinct_inputs": len(inputs),
        "compared_means": len(checks),
        "maximum_mean_error": max_delta if checks or mistakes["recovered_mean"] else None,
        "adjacent_airflow_pairs": pairs,
        "equal_last_observed_flow": equal,
        "distinct_matching_flows": len(matching),
        "register_reads": register_reads,
        "register_positions": len(addresses),
        "cross_checks": repeated_registers,
        "additional_retained_seconds": recovered,
        "controls_outputs": False,
        "physical_operation_verified": False,
    }
