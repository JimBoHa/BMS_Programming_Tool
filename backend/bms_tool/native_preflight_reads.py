"""Keep brief read losses local to a grouped review, before the transfer has an intent."""

import asyncio
from contextlib import contextmanager
from datetime import UTC, datetime

KEY = "grouped_preflight_reads"
FIELDS = frozenset(
    (
        "object-identifier",
        "object-name",
        "model-name",
        "firmware-revision",
        "vendor-identifier",
        "system-status",
        "last-restore-time",
        "device-type",
        "out-of-service",
        "reliability",
        "priority-array",
        "state-text",
        "present-value",
        "relinquish-default",
    )
)
ATOMIC = frozenset((81, 85, 103, 117, 787, 863, 1291, 1292, 3368))
FAN_TOTALS = "parallel fan runtime inspection"


def atomic_property(session, pid):
    """Only the separate fan inspection can retry change counts and elapsed time."""
    return pid in ATOMIC or (pid in (15, 33) and KEY in session and session[KEY][0] == FAN_TOTALS)


class NoPropertyReply(TimeoutError):
    """One dispatched atomic ReadProperty had no response on the selected route."""


@contextmanager
def scope(session, stage, misses, *, enabled=True):
    if not enabled:
        yield
        return
    if KEY in session:
        raise ValueError("A preflight read is already active for this station.")
    session[KEY] = (stage, misses)
    try:
        yield
    finally:
        session.pop(KEY, None)


async def checked(path, session, obj, prop, read, *, atomic=False):
    """Allow two retries for a lost property and four across the whole preflight."""
    phase, missed = session[KEY]
    error = NoPropertyReply if atomic else TimeoutError
    for attempt in range(3):
        try:
            return await read()
        except error as exc:
            path._guard(session)
            if session.get("ignored_router_packets", 0):
                raise ValueError("The route changed during the preflight read.") from exc
            if attempt == 2 or len(missed) >= 4:
                raise ValueError(
                    f"No reply during {phase} for {obj} {prop}. "
                    "The preflight is incomplete. No application transfer started."
                ) from exc
            missed.append(
                {
                    "phase": phase,
                    "object": str(obj),
                    "property": prop,
                    "at": datetime.now(UTC).isoformat(),
                }
            )
            await asyncio.sleep(0.25 * (attempt + 1))
            path._guard(session)
            if session.get("ignored_router_packets", 0):
                raise ValueError("The route changed between preflight reads.") from exc
