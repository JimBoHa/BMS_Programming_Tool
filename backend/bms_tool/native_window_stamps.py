"""Read-only timing on the device that evaluates the sampling drawing."""

import math
import statistics

from bacpypes3.apdu import ReadPropertyMultipleACK, ReadPropertyMultipleRequest
from bacpypes3.basetypes import PropertyReference, ReadAccessSpecification
from bacpypes3.primitivedata import ObjectIdentifier, Time

from . import native_observation_reads as reads
from . import native_window_cadence as cadence
from . import native_window_registers as registers

PROFILE = "controller-window-time/1"
INDICATION = "airflow-indication/1"
CLOCK_SETTLING = "clock-settling/1"
MAX_DIFFERENCE = registers.MAX_COUNTDOWN_HUNDREDTHS
DAY = 24 * 3600 * 100
LOCAL_TIME = 57
MAX_SPAN = 10  # Hundredths of a second between controller timestamps.
SETTLE = 15
LATE = 45
SKEW = 5


def _stamp(row, device):
    if str(row.objectIdentifier) != device or len(row.listOfResults) != 1:
        raise ValueError("Missing the selected device's time witness.")
    field = row.listOfResults[0]
    if (
        int(field.propertyIdentifier) != LOCAL_TIME
        or field.propertyArrayIndex is not None
        or field.readResult.propertyValue is None
    ):
        raise ValueError("Missing the requested controller time.")
    try:
        value = field.readResult.propertyValue.cast_out(Time)
        hour, minute, second, fraction = value
    except Exception as exc:
        raise ValueError("Expected one BACnet Time value.") from exc
    if any(not 0 <= part < limit for part, limit in zip(value, (24, 60, 60, 100), strict=True)):
        raise ValueError("A controller time field is missing or out of range.")
    return ((hour * 60 + minute) * 60 + second) * 100 + fraction


async def sample(native, session, device, selectors):
    from .native_inline_activation import sample_requests, sample_values

    def time_read():
        return ReadAccessSpecification(
            objectIdentifier=ObjectIdentifier(device),
            listOfPropertyReferences=[PropertyReference(propertyIdentifier=LOCAL_TIME)],
        )

    request = ReadPropertyMultipleRequest(
        listOfReadAccessSpecs=[time_read(), *sample_requests(selectors), time_read()]
    )
    reply = await native.files.exchange(session, request, ReadPropertyMultipleACK)
    if len(reply.listOfReadAccessResults) < 3:
        raise ValueError("Incomplete controller time brackets.")
    first, *results, last = reply.listOfReadAccessResults
    bounds = [_stamp(first, device), _stamp(last, device)]
    return sample_values(selectors, results), bounds


def prepare(options, mode):
    """Validate the layout before starting an attempt or opening a device connection."""
    late = getattr(options, "late_samples", False)
    indication = getattr(options, "airflow_indication", False)
    settling = getattr(options, "clock_settling", False)
    if settling and (
        mode != "clock-30"
        or options.method != "controller-time"
        or not options.centered_registers
        or indication
        or late
    ):
        raise ValueError("Clock settling requires centered controller-time clock reads alone.")
    if indication and (
        mode != "airflow-30"
        or options.method != "controller-time"
        or not options.centered_registers
        or late
    ):
        raise ValueError(
            "The airflow indication requires centered controller-time airflow reads alone."
        )
    if late and not options.centered_registers:
        raise ValueError("Late sampling requires centered registers and controller timing.")
    if options.centered_registers and (
        options.method != "controller-time" or mode not in ("airflow-30", "clock-30")
    ):
        raise ValueError("Centered reads require 30 registers and controller timing.")
    if options.method == "controller-time":
        return begin(
            options.device,
            centered=options.centered_registers,
            late=late,
            indication=indication,
            clock_settling=settling,
        )
    return None


def begin(device, *, centered=False, late=False, indication=False, clock_settling=False):
    evidence = {"profile": PROFILE, "device": device, "bounds": []}
    if clock_settling:
        if not centered or late or indication:
            raise ValueError("Clock settling requires centered reads alone.")
        evidence["profile"] = CLOCK_SETTLING
    if indication:
        if not centered or late:
            raise ValueError("The airflow indication requires centered reads alone.")
        evidence["profile"] = INDICATION
    if late:
        if not centered:
            raise ValueError("Late sampling requires centered registers.")
        evidence["late_check"] = LATE
    if centered:
        evidence["register_layout"] = "centered"
    return evidence


class Clock:
    """Intersect countdown intervals using only device clocks and host times.

    The device can reply well after evaluating a read. Host timestamps still
    bound all requests and interruptions. Both clocks must remain consistent.
    Never consult a sampled signal, an individual register or the mean here.
    """

    def __init__(self, *, target_rollover=False, late=False, indication=False):
        self.indication = indication
        self.difference = 0
        self.realignments = 0
        self.global_low, self.global_high = -math.inf, math.inf
        self.target_rollover = target_rollover
        self.late = late
        self.rolled_over = False
        self.previous = None
        self.last = None
        self.tick = 0
        self.low, self.high = -math.inf, math.inf
        self.min_offset, self.max_offset = -math.inf, math.inf
        self.covered = set()
        self.durations = []
        self.pair = False
        self.trying = False
        self.previous_observed = None
        self.elapsed = 0
        self.seconds = 0
        self.host_end = None

    def add(self, row, bounds, *, calibration, recovered=False):
        if (
            not isinstance(bounds, list)
            or len(bounds) != 2
            or any(type(t) is not int or t < 0 or t >= DAY for t in bounds)
        ):
            raise ValueError("Invalid controller time witness.")
        stamp, end = bounds
        start, stop = row["requested"], row["received"]
        self.host_end = stop
        span = (end - stamp) % DAY
        if span > MAX_SPAN or span > (stop - start) * 100 + SKEW:
            raise ValueError("Controller time brackets are too far apart.")
        if self.last is not None:
            gap = (stamp - self.last) % DAY
            if not 0 < gap <= (100 * (reads.MAX_GAP + 3) if recovered else 500):
                raise ValueError("Controller time stopped, reversed or jumped.")
            self.elapsed += gap
        self.last = end
        self.seconds = self.elapsed
        self.elapsed += span
        self.min_offset = max(self.min_offset, self.elapsed - 100 * stop)
        self.max_offset = min(self.max_offset, self.seconds - 100 * start)
        if self.min_offset > self.max_offset + SKEW:
            raise ValueError("Host and controller clocks disagree.")
        first_tick = None
        for name in ("clock", "closing_clock"):
            phase = registers.countdown(row[name])
            if self.previous is not None:
                self.tick += (self.previous - phase) % 60
            self.previous = phase
            if first_tick is None:
                first_tick = self.tick
            self.low = max(self.low, self.seconds - 100 * (self.tick + 1))
            self.high = min(self.high, self.elapsed - 100 * self.tick)
        self.global_low = max(self.global_low, self.low)
        self.global_high = min(self.global_high, self.high)
        self.difference = max(0, self.global_low - self.global_high)
        if self.difference > (MAX_DIFFERENCE if self.indication else SKEW):
            raise ValueError("Controller clock and countdown disagree.")
        if self.low > self.high + SKEW:
            # Keep the whole-run bound. Discard the obsolete estimate of the
            # tick origin, never use the disputed read as a settled sample.
            self.realignments += 1
            self.low = self.seconds - 100 * (first_tick + 1)
            self.high = self.elapsed - 100 * self.tick
            return False
        if calibration:
            return False
        self.durations.append(stop - start)
        # At the leading edge the countdown can already be new while the
        # computed outputs still describe the previous second. The guard
        # applies to every frame, even one whose measurements happen to fit.
        settled = self.stable(row, LATE if self.late else SETTLE)
        if settled:
            self.covered.add(self.tick % 60)
            self.pair |= self.previous_observed == self.tick
            self.rolled_over |= self.previous == 59 and self.previous_observed == self.tick - 1
            self.previous_observed = self.tick
        return settled

    def stable(self, row, hundredths):
        return (
            row["clock"] == row["closing_clock"]
            and self.seconds - self.tick * 100 >= self.high + hundredths
        )

    def delay(self, *, calibrating=False):
        if calibrating:
            # Vary the request spacing even on an almost one-second link.
            return cadence.PAUSE + (self.tick % 4) * 0.055
        recent = self.durations[-24:]
        travel = statistics.median(recent) if recent else 0.8
        earliest = self.host_end + cadence.PAUSE
        # Local time at the end of an attributed reply gives a lower
        # bound for the offset, independent of the host's wall clock.
        origin = ((self.low + self.high) / 2 - self.min_offset) / 100
        focus = self.target_rollover and len(recent) >= 6
        arrival = 0.56 if self.pair else (0.54 if focus else 0.44)
        if self.late and recent:
            # Aim at the later part of the interval using only the clock and
            # measured travel time. Actual replies still face both checks.
            origin = (self.high - self.min_offset) / 100
            arrival = 0.80
            if self.indication and self.pair and self.tick >= 60:
                # After the first cycle, aim closer to the middle of the
                # settled interval. Leave room for routing jitter before
                # the next tick without using any signal values.
                arrival = 0.65
            if self.indication and not self.pair:
                # Leave time for a second settled observation. Vary the
                # request phase so periodic serial delays cannot pin both
                # requests to opposite sides of every second boundary.
                arrival = (0.54, 0.63, 0.72, 0.80)[self.tick % 4]
        aim = origin + arrival - min(1.15, max(0.15, travel))
        # On a slow route the same pair of positions can be skipped every
        # minute. Try to observe zero and follow promptly with a separate
        # request for 59. Only two settled replies prove the transition.
        if focus and not self.rolled_over:
            if self.previous == 0 and self.previous_observed == self.tick and not self.trying:
                self.trying = True
                return cadence.PAUSE
            if self.previous in (1, 2, 3):
                at_zero = aim + self.tick + self.previous
                # Do not wait more than two extra seconds, or aim for an
                # already elapsed second. Cadence also limits every gap.
                pause_budget = 1.2 if self.late and self.indication else 2
                if earliest - 1 < at_zero <= earliest + pause_budget:
                    self.trying = False
                    return max(cadence.PAUSE, at_zero - self.host_end)
        # After a slow reply the device may have sampled much earlier.
        # Give a second poll a chance in that case, without chaining pairs.
        margin = 0.35 if focus else 0.0
        if (
            not self.trying
            and not self.pair
            and self.previous_observed == self.tick
            and recent
            and earliest + min(recent) < origin + self.tick + 1 + margin
        ):
            self.trying = True
            return cadence.PAUSE
        self.trying = False
        # A periodic route can return every countdown position but never
        # return twice in one second. After a full minute, alternate the
        # usual targeting with a minimum pause until a real pair arrives.
        # When alternation also locks onto the route's cycle, vary the
        # spacing again. Keep one targeted request in seven and preserve
        # the usual pause after every read. Reserve the end of the minute
        # for any outstanding rollover.
        if (
            focus
            and not self.late
            and not self.pair
            and self.tick >= 75
            and travel >= 0.60
            and len(self.durations) % (2 if self.tick < 150 else 7)
            and (self.rolled_over or self.previous not in (0, 1, 2, 3))
        ):
            return cadence.PAUSE
        tick = math.ceil(earliest - aim)
        # Preserve time for a delayed response before the next station
        # timestamp. Do not skip a covered second after a long planned wait.
        room_to_skip = not (self.late and self.indication) or aim + tick - self.host_end < 0.44
        if (
            room_to_skip
            and self.tick >= 60
            and tick % 60 in self.covered
            and (tick + 1) % 60 not in self.covered
        ):
            tick += 1
        return max(cadence.PAUSE, aim + tick - self.host_end)


def compare(mode, rows, selectors, slots, calibration, evidence, device):
    """Replay the raw time brackets before interpreting any measurements."""
    centered = isinstance(evidence, dict) and evidence.get("register_layout") == "centered"
    keys = {"profile", "device", "bounds"}
    if centered:
        keys.add("register_layout")
    late = centered and type(evidence.get("late_check")) is int and evidence["late_check"] == LATE
    if late:
        keys.add("late_check")
    indication = isinstance(evidence, dict) and evidence.get("profile") == INDICATION
    settling = isinstance(evidence, dict) and evidence.get("profile") == CLOCK_SETTLING
    if (indication or settling) and evidence.get("missed_polls"):
        keys.add("missed_polls")
    if (
        not isinstance(evidence, dict)
        or set(evidence) != keys
        or evidence["profile"] not in (PROFILE, INDICATION, CLOCK_SETTLING)
        or (settling and (mode != "clock-30" or not centered or late))
        or (indication and (mode != "airflow-30" or not centered or late))
        or evidence["device"] != device
        or not isinstance(evidence["bounds"], list)
        or len(evidence["bounds"]) != len(calibration) + len(rows)
    ):
        raise ValueError("Missing, extra or mismatched controller time brackets.")
    gaps = cadence.validate(
        calibration,
        rows,
        missed=evidence.get("missed_polls"),
        controller_time=True,
        bounded_countdown=indication or settling,
    )
    clock = Clock(indication=indication or settling)
    measured = []
    later = []
    early = []
    for i, (row, times) in enumerate(zip(calibration + rows, evidence["bounds"], strict=True)):
        aligning = i < len(calibration)
        stable = clock.add(row, times, calibration=aligning, recovered=i in gaps)
        if not aligning:
            measured.append(stable)
            if late or settling:
                later.append(stable and clock.stable(row, LATE))
            if settling and stable and clock.elapsed - clock.tick * 100 - clock.low < LATE:
                early.append(i - len(calibration))
    checked = registers.compare(
        mode,
        rows,
        selectors,
        slots,
        device_frames=measured,
        centered=centered,
        indication=indication,
        bounded_countdown=indication or settling,
        poll_gaps={i - len(calibration) for i in gaps if i >= len(calibration)},
    )
    if gaps:
        checked["missed_polls"] = len(evidence["missed_polls"])
    if settling:
        # Select frames exclusively by their controller timestamps. The second
        # replay has to prove every phase, slot, rollover and mean on its own.
        # The earlier pass remains a veto except for exactly the previous
        # deterministic mean before the settling boundary.
        standard = checked
        checked = registers.compare(
            mode,
            rows,
            selectors,
            slots,
            device_frames=later,
            centered=True,
            bounded_countdown=True,
            poll_gaps={i - len(calibration) for i in gaps if i >= len(calibration)},
        )
        held = []
        for index in early:
            row = rows[index]
            phase = registers.countdown(row["clock"])
            prior = math.fsum((phase + j) % 60 for j in range(2, 32)) / 30
            if row["mean"] == prior:
                held.append(index)
        if standard["errors"] != ({"mean": len(held)} if held else {}):
            checked["status"] = "mismatch"
            checked["errors"]["early_disagreement"] = 1
        checked.update(standard_replay=standard, early_previous_mean_reads=held)
        if gaps:
            checked["missed_polls"] = len(evidence["missed_polls"])
    if indication or settling:
        checked.update(
            max_countdown_difference_hundredths=clock.difference,
            allowed_countdown_difference_hundredths=MAX_DIFFERENCE,
            realignments=clock.realignments,
        )
    if late:
        # Preserve all normal comparisons, including faults involving early
        # samples. The second independent replay can only make this stricter.
        second = registers.compare(mode, rows, selectors, slots, device_frames=later, centered=True)
        checked["standard_status"] = checked["status"]
        checked["late_replay"] = {**second, "settling_hundredths": LATE}
        if second["status"] == "mismatch" or checked["status"] == "matched":
            checked["status"] = second["status"]
    return {
        **checked,
        "time_source": evidence["profile"],
        "settling_hundredths": LATE if settling else SETTLE,
        "long_host_reads": sum(r["received"] - r["requested"] >= 1 for r in rows),
        "max_device_span_hundredths": max((b - a) % DAY for a, b in evidence["bounds"]),
    }
