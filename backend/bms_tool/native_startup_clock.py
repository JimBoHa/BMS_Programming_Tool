"""Read a controller's calendar independently of its application timers."""

import time
from datetime import UTC, date, datetime, timedelta

from bacpypes3.basetypes import ServicesSupported
from bacpypes3.primitivedata import Boolean, Date, Integer, Time

from .instance_method import IDENTITY_FIELDS
from .mce_wire import VENDOR
from .property_evidence import PropertyEvidence

CLOCK_FIELDS = (
    "object-identifier",
    *IDENTITY_FIELDS,
    "system-status",
    "protocol-services-supported",
    "utc-offset",
    "daylight-savings-status",
    "local-date",
    "local-time",
)


def _date(value):
    if not isinstance(value, Date) or len(value) != 4 or 255 in value:
        raise ValueError("A specific controller calendar date is required.")
    year, month, day, weekday = value
    result = date(year + 1900, month, day)
    if result.isoweekday() != weekday:
        raise ValueError("Controller calendar date and day of week disagree.")
    return result


def _wall_clock(day, value):
    if not isinstance(value, Time) or len(value) != 4 or 255 in value:
        raise ValueError("A specific controller local time is required.")
    hour, minute, second, hundredths = value
    return datetime(day.year, day.month, day.day, hour, minute, second, hundredths * 10000)


def _comparison(local, offset, daylight, before, after, elapsed):
    if not isinstance(offset, Integer) or not -840 <= offset <= 840:
        raise ValueError("The controller must report its standard UTC offset in minutes.")
    if not isinstance(daylight, Boolean) or int(daylight) not in (0, 1):
        raise ValueError("The controller must report its daylight saving state.")
    seconds = (after - before).total_seconds()
    if not 0 <= seconds <= 10 or abs(seconds - elapsed) > 0.5:
        raise ValueError("The reference clock changed or the time read took too long.")
    # BACnet reports minutes west of UTC. Daylight adjustment is installation
    # specific. Never assume an hour or interpret an ambiguous local time.
    reset = local.year == 1970 and before.year > 1971
    if daylight:
        return ("startup-epoch" if reset else "daylight-adjustment-unknown"), None
    sample = (local + timedelta(minutes=int(offset))).replace(tzinfo=UTC)
    minimum = (sample - after).total_seconds()
    maximum = (sample - before).total_seconds()
    if reset:
        status = "startup-epoch"
    elif minimum > 60 or maximum < -60:
        status = "outside-tolerance"
    elif minimum >= -60 and maximum <= 60:
        status = "within-tolerance"
    else:
        status = "uncertain-at-boundary"
    return status, [minimum, maximum]


async def inspect_clock(native, options):
    """Use one pinned path, two identities and no backup or time services."""
    async with native.operation(options.operation_id, "inspect-startup-clock"):
        native.available(options)
        async with native.path._path(options) as session:
            guard = PropertyEvidence(native.path)
            guard.pin(session, options.router)
            device = options.device
            # This path is private to this inspection. Preserve the ordinary
            # deadline for unrelated properties and every other session.
            session["slow_identity_properties"] = frozenset((device, key) for key in CLOCK_FIELDS)

            async def read(prop):
                native.phase("clock-read-" + prop)
                guard.guard(session)
                value = await native.path._read(session, device, prop)
                guard.guard(session)
                return value

            async def identity():
                native.phase("clock-controller-identity")
                guard.guard(session)
                current = await native.instances._identity(session, device)
                if current["vendor-identifier"] != VENDOR:
                    raise ValueError("The selected station is outside this controller family.")
                if await read("system-status") != 0:
                    raise ValueError("The selected controller is not operational.")
                return current

            async def zone():
                return await read("utc-offset"), await read("daylight-savings-status")

            native.phase("read-controller-calendar")
            first = await identity()
            services = await read("protocol-services-supported")
            if not isinstance(services, ServicesSupported):
                raise ValueError("Invalid controller services bit string.")
            offset, daylight = await zone()
            day = _date(await read("local-date"))
            start = time.monotonic()
            before = datetime.now(UTC)
            local = _wall_clock(day, await read("local-time"))
            after = datetime.now(UTC)
            elapsed = time.monotonic() - start
            if _date(await read("local-date")) != day or await zone() != (offset, daylight):
                raise ValueError("Controller date or time zone changed. Read the clock again.")
            if await identity() != first or session.get("ignored_router_packets", 0):
                raise ValueError("Controller identity or route changed during the clock check.")
            native.available(options)
            guard.guard(session)
            status, difference = _comparison(local, offset, daylight, before, after, elapsed)
            return {
                "profile": "controller-startup-clock/1",
                "target": native.target(options),
                "identity": first,
                "read_only": True,
                "controller_local": local.isoformat(timespec="milliseconds"),
                "utc_offset_minutes_west": int(offset),
                "daylight_saving": bool(daylight),
                "reference": "studio-host-utc",
                "read_started_utc": before.isoformat(),
                "read_finished_utc": after.isoformat(),
                "controller_minus_reference_seconds": difference,
                "tolerance_seconds": 60,
                "status": status,
                "advertised_services": {
                    name: bool(services[index]) if index < len(services) else None
                    for name, index in (
                        ("local_time_sync", ServicesSupported.timeSynchronization),
                        ("utc_time_sync", ServicesSupported.utcTimeSynchronization),
                    )
                },
                "application_execution_verified": False,
                "authorizes_transfer": False,
            }
