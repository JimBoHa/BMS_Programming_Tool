"""Schedule reads from a countdown alone. Never inspect the values being tested."""

import math

from . import native_observation_reads as reads
from . import native_window_registers as retained

CALIBRATION = 18
PAUSE = 0.15


class Cadence:
    """Bound the start of the first elapsed second with every clock bracket."""

    def __init__(self, *, controller_time=False, bounded_countdown=False):
        if bounded_countdown and not controller_time:
            raise ValueError("A bounded countdown requires controller time evidence.")
        self.bounded_countdown = bounded_countdown
        self.poll_limit = (
            retained.STAMPED_POLL_SECONDS if controller_time else retained.HOST_POLL_SECONDS
        )
        self.lower = -math.inf
        self.upper = math.inf
        self.previous = None
        self.advance = 0
        self.stop = None
        self.previous_stable = None
        self.repeated = False
        self.covered = set()
        self.earliest_start = math.inf
        self.slow_reply = False
        self.pair_in_progress = False

    def add(self, row, *, calibrating=False, recovered=False):
        start, stop = row["requested"], row["received"]
        if (
            not 0 <= start <= stop < math.inf
            or start >= retained.MAX_SECONDS
            or stop - start > self.poll_limit
            or (
                self.stop is not None
                and not 0 <= start - self.stop <= (reads.MAX_GAP if recovered else 2.5)
            )
        ):
            raise ValueError("Interrupted countdown observation.")
        self.stop = stop
        for key in ("clock", "closing_clock"):
            phase = retained.countdown(row[key])
            if self.previous is not None:
                self.advance += (self.previous - phase) % 60
            self.previous = phase
            self.lower = max(self.lower, start - self.advance - 1)
            self.upper = min(self.upper, stop - self.advance)
            if retained.incompatible_origin(
                self.lower, self.upper, bounded_countdown=self.bounded_countdown
            ):
                raise ValueError("No common countdown origin across the timing observations.")
        # Only use clocks and request times for planning. A slow round trip
        # leaves little time for a second independent poll within one tick.
        self.slow_reply |= stop - start >= 0.6
        if calibrating and row["clock"] == row["closing_clock"]:
            self.earliest_start = min(self.earliest_start, start - self.advance)
        if not calibrating and row["clock"] == row["closing_clock"] and stop - start < 1:
            self.repeated |= self.previous_stable == self.advance
            self.previous_stable = self.advance
            self.covered.add(self.advance % 60)

    def delay(self, *, allow_pair):
        # A countdown can change before downstream arithmetic executes.
        # Aim into the next bin. Allow a second independent read only after
        # a quick response, well before the next planned request.
        origin = (self.lower + self.upper) / 2
        aim = origin + (0.27 if self.repeated else 0.10)
        pair_spacing = 0.65
        if self.slow_reply and not self.repeated and math.isfinite(self.earliest_start):
            aim = min(aim, max(aim - 0.40, self.earliest_start + 0.12))
            pair_spacing = 0.83
        earliest = self.stop + PAUSE
        # Give a second poll time to finish before the next tick.
        # Guard against chaining extra reads. The countdown must still be
        # observed twice in independent responses for a repeat to count.
        if (
            allow_pair
            and not self.repeated
            and not self.pair_in_progress
            and 0 < earliest - aim - self.advance <= pair_spacing
        ):
            self.pair_in_progress = True
            return PAUSE
        self.pair_in_progress = False
        # Avoid locking on to alternating countdown values. After a cycle,
        # if the next position is covered, favor its missing neighbor. Wait
        # at most one extra second and retain every observation.
        tick = math.ceil(earliest - aim)
        if (
            self.slow_reply
            and self.advance >= 60
            and tick % 60 in self.covered
            and (tick + 1) % 60 not in self.covered
        ):
            tick += 1
        return max(PAUSE, aim + tick - self.stop)

    def calibrate(self, duration):
        """Vary request phase to avoid aliasing on a slow controller.

        Estimate a transition in request time from the earliest and latest
        clock requests within their seconds. This estimate only schedules a
        poll. Replay and qualification still use both actual timestamps.
        """
        if not self.slow_reply or not math.isfinite(self.earliest_start):
            return max(PAUSE, 0.72 - duration)
        aim = (self.earliest_start + self.lower) / 2
        return max(PAUSE, aim + math.ceil(self.stop + PAUSE - aim) - self.stop)


def validate(
    calibration, observations, *, missed=None, controller_time=False, bounded_countdown=False
):
    """Check the complete acquisition timescale again on journal replay."""
    if (
        not isinstance(calibration, list)
        or len(calibration) != CALIBRATION
        or not observations
        or len(calibration) + len(observations) > retained.MAX_REQUESTS
    ):
        raise ValueError("Invalid aligned sampling count.")
    gaps = reads.gaps(calibration + observations, missed, retained.MAX_REQUESTS)
    plan = Cadence(controller_time=controller_time, bounded_countdown=bounded_countdown)
    for i, row in enumerate(calibration):
        if set(row) != {"requested", "received", "clock", "closing_clock"}:
            raise ValueError("Only clock observations are valid during alignment.")
        plan.add(row, calibrating=True, recovered=i in gaps)
    for i, row in enumerate(observations, len(calibration)):
        plan.add(row, recovered=i in gaps)
    return gaps
