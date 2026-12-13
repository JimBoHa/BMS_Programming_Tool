"""Bounded recovery of unanswered polls in a read-only controller observation."""

import asyncio
import math

from .application_files import MissingPollReply

MAX_MISSES = 8
MAX_CONSECUTIVE = 2
MAX_GAP = 15.0
BACKOFF = (0.25, 0.50)


async def poll(native, session, lost, index, read, elapsed, *, deadline, limit):
    """Start a new RPM each time. Never add a row or advance the register hint on silence."""
    start = requested = elapsed()
    attempt = 0
    if lost is None:
        return requested, await read()
    if "track_observation_poll" in session:
        raise ValueError("Overlapping observation reads.")
    while True:
        if requested >= min(deadline, start + MAX_GAP) or index + len(lost) >= limit:
            raise TimeoutError("No read budget remains for a fresh observation.")
        session["track_observation_poll"] = True
        try:
            value = await read()
        except MissingPollReply:
            expired = elapsed()
            native.path._guard(session)
            if (
                session.get("ignored_router_packets", 0)
                or attempt >= MAX_CONSECUTIVE
                or len(lost) >= MAX_MISSES
                or index + len(lost) + 1 >= limit
                or expired + BACKOFF[attempt] >= min(deadline, start + MAX_GAP)
            ):
                raise
        else:
            return requested, value
        finally:
            session.pop("track_observation_poll", None)
        lost.append([index, requested, expired])
        await asyncio.sleep(BACKOFF[attempt])
        native.path._guard(session)
        if session.get("ignored_router_packets", 0):
            raise ValueError("Unverified route while awaiting a new observation.")
        requested = elapsed()
        attempt += 1


def gaps(rows, missed, limit):
    """Check the full request count and retain each unsuccessful interval on replay."""
    if missed is None:
        return set()
    if not isinstance(missed, list) or len(missed) > MAX_MISSES or len(rows) + len(missed) > limit:
        raise ValueError("Invalid observation read budget.")
    last_miss = {}
    previous = -1
    count = 0
    stop = 0
    for item in missed:
        if not isinstance(item, list) or len(item) != 3:
            raise ValueError("Invalid missed poll evidence.")
        index, start, end = item
        if (
            type(index) is not int
            or not 0 <= index < len(rows)
            or index < previous
            or any(type(t) not in (float, int) or not math.isfinite(t) for t in (start, end))
        ):
            raise ValueError("Invalid missed poll index or timing.")
        prior = rows[index - 1]["received"] if index else 0
        if previous != index:
            count = 0
            stop = prior
        resumed = rows[index]["requested"]
        if (
            count >= MAX_CONSECUTIVE
            or not stop <= start < end <= resumed
            or (count and start - stop < BACKOFF[count - 1] - 0.01)
            or start - stop > 2.5
            or resumed - prior > MAX_GAP
            or resumed - end < BACKOFF[count] - 0.01
        ):
            raise ValueError("Invalid missed poll interval.")
        stop = end
        previous = index
        count += 1
        last_miss[index] = end
    for index, last in last_miss.items():
        if rows[index]["requested"] - last > 2.5:
            raise ValueError("Unexplained gap after a missed poll.")
    return set(last_miss)
