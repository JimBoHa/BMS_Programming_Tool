"""Explain a saved elapsed-time regression without accepting it or editing the counter."""

import asyncio
from contextlib import contextmanager
from datetime import UTC, datetime

from bacpypes3.errors import DecodingError, InvalidTag
from bacpypes3.primitivedata import Boolean, CharacterString, Enumerated, ObjectIdentifier, Unsigned

from .application_files import MissingElapsedReply
from .instance_method import IDENTITY_FIELDS
from .moi_identity import MoiIdentity, sha


class SavedCounterMismatch(ValueError):
    def __init__(self, change):
        self.change = change
        super().__init__(
            "A restored saved value differs beyond qualified advancing runtime counters."
        )


@contextmanager
def counter_reads(native, session, device, missed):
    """Recover individual lost reads only during post-transfer counter inspection."""
    if missed is None:
        yield native.input_atomic
        return
    if "elapsed_identity_reads" in session or "elapsed_probe_property" in session:
        raise ValueError("A counter observation is already in progress.")

    def guard():
        native.path._guard(session)
        if session.get("ignored_router_packets", 0):
            raise ValueError("The counter observation route is uncertain.")

    async def checked(obj, prop, read, *, error=TimeoutError):
        guard()
        try:
            value = await read()
        except error:
            guard()
            if len(missed) >= 2:
                raise
            log = dict(
                object=str(obj), property=prop, at=datetime.now(UTC).isoformat(), received=False
            )
            missed.append(log)
            await asyncio.sleep(0.25)
            guard()
            value = await read()
            guard()
            log["received"] = True
        guard()
        return value

    async def atomic(channel, obj, pid, datatype):
        if channel is not session or "elapsed_probe_property" in session:
            raise ValueError("Unexpected counter read context.")
        session["elapsed_probe_property"] = (obj, pid)
        try:
            return await checked(
                obj,
                pid,
                lambda: native.input_atomic(session, obj, pid, datatype),
                error=MissingElapsedReply,
            )
        finally:
            session.pop("elapsed_probe_property", None)

    properties = frozenset((device, key) for key in ("object-identifier", *IDENTITY_FIELDS))
    session["elapsed_identity_reads"] = properties, checked
    try:
        yield atomic
    finally:
        session.pop("elapsed_identity_reads", None)


async def inspect_elapsed(native, session, intent, files, change, *, missed=None):
    """Corroborate the property on the physical object twice and recheck the station.

    The application property is an initial value. Saved storage and the running
    BACnet counter are distinct evidence. Even an exact live match leaves the
    file regression unresolved.
    """
    from .native_snapshot_restore import records

    report = {
        "profile": "native-counter-readback/1",
        "status": "unconfirmed",
        "writes": 0,
        "saved_counter_verified": False,
    }
    try:
        identity = intent["identity"]
        device = identity["device"]
        if change["property"] != 33 or change["property_name"] != "Elapsed Active Time":
            return None
        app = MoiIdentity(files[3])
        if sha(app.data) != intent["native_payload_sha256"]:
            return None
        entry = records(app)[(change["class"] << 22) | change["instance"]]
        read = app.reader.scalar
        obj = read(entry, 75)
        name = read(entry, 2390)
        stored, expected = change["current_saved_value"], change["application_value"]
        if (
            not isinstance(obj, str)
            or int(ObjectIdentifier(obj)[0]) not in (3, 4, 5)
            or not isinstance(name, str)
            or not name.strip()
            or sum(read(r, 75) == obj for r in app.records) != 1
            or type(expected) is not int
            or read(entry, 33) != expected
            or type(stored) is not int
            or not 0 <= stored < expected <= 4294967295
        ):
            return None
        report.update(object=obj, property=33, application_seconds=expected, saved_seconds=stored)

        async def station():
            if (await native.identity(session, device))[0] != identity or int(
                await atomic(session, device, 112, Enumerated)
            ) != 0:
                raise ValueError("The responding controller changed or is no longer operational.")

        async def point():
            if (
                str(await atomic(session, obj, 75, ObjectIdentifier)) != obj
                or str(await atomic(session, obj, 77, CharacterString)) != name
                or int(await atomic(session, obj, 103, Enumerated)) != 0
                or bool(await atomic(session, obj, 81, Boolean))
            ):
                raise ValueError("The elapsed-time point identity or quality changed.")
            value = int(await atomic(session, obj, 33, Unsigned))
            if not 0 <= value <= 4294967295:
                raise ValueError("Elapsed time is outside the unsigned counter range.")
            return value

        with counter_reads(native, session, device, missed) as atomic:
            await station()
            left = await point()
            right = await point()
            await station()
        if left != right:
            raise ValueError("The operating elapsed counter changed during observation.")
        state = (
            "live_matches_application"
            if left == expected
            else "live_matches_storage"
            if left == stored
            else "live_differs_from_both"
        )
        report.update(status=state, live_seconds=left)
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        TimeoutError,
        OSError,
        AttributeError,
        DecodingError,
        InvalidTag,
    ) as exc:
        report["error"] = (str(exc) or type(exc).__name__)[:192]
    return report
