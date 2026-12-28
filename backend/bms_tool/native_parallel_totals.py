"""Read a parallel fan's live runtime counters against one exact retained application."""

from bacpypes3.primitivedata import Boolean, CharacterString, Enumerated, ObjectIdentifier, Unsigned
from pydantic import Field, StrictBool

from . import native_preflight_reads as preflight
from .application_store import utc
from .device_details import DeviceDetailsRequest
from .moi_identity import MoiIdentity, seal, sha
from .native_inline_monitor import FIRMWARE, MODELS, single
from .native_parallel_observation import fan_at_rest
from .native_parallel_reheat import topology
from .native_snapshot_restore import Hash, Identifier, current_guard, merged, records
from .property_evidence import PropertyEvidence

PROFILE = "native-parallel-fan-totals/1"
FIELDS = {"changes": 15, "seconds": 33}
POINTS = {"fan_command": 239, "fan_status": 242}
OCCUPANCY = "temporary_occupancy"
COMMAND_COUNTERS = {"fan_command": 239, OCCUPANCY: 168}


def supports_command_zone(identity):
    """Only these FX versions share the reviewed zone relay and counter layout."""
    return (
        identity.get("vendor-identifier") == 5
        and identity.get("model-name") == "FX-PCV1630-0"
        and identity.get("firmware-revision") in (FIRMWARE, "6.2.2.6")
    )


def relay_only(points):
    return set(points) == COMMAND_COUNTERS.keys()


class FanTotalsReview(DeviceDetailsRequest):
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    capture_id: Identifier
    snapshot_sha256: Hash
    command_only: StrictBool = Field(default=False, exclude_if=lambda v: not v)
    include_occupancy: StrictBool = Field(default=False, exclude_if=lambda v: not v)


def classes(include_occupancy):
    return {**POINTS, OCCUPANCY: 168} if include_occupancy else POINTS


def retained(files, identity, *, include_occupancy=False, command_only=False):
    _, app, *_ = merged(files)
    from . import native_reheat_60_pilot as fx

    summary = app.summary()
    legacy = fx.identity_matches(identity)
    if legacy != (summary["format_versions"] == fx.FORMAT) or (legacy and not include_occupancy):
        raise ValueError("Verify both fan and temporary occupancy totals on release 60.")
    if (
        identity["model-name"] not in MODELS
        or (not legacy and identity["firmware-revision"] not in (FIRMWARE, "6.2.2.6"))
        or summary["name"] != identity["object-name"]
        or summary["model"] != identity["model-name"]
        or str(ObjectIdentifier((8, app.instance))) != identity["device"]
    ):
        raise ValueError("Select the exact release-62 fan controller used for this backup.")
    root = single((r for r in app.records if r["class_id"] == 575), "Expected one root.")
    graph = app.reader.diagram(app.reader.scalar(root, 32527), retained_activity_refs=True)
    # The same history survives a change to the heat wire. Identify the
    # existing relay chain independently for the captured and installed images.
    zones = [b for b in graph["blocks"] if b["class_id"] == 536 and b.get("name") == "FAN OUTPUT"]
    if command_only and not (
        zones
        and include_occupancy
        and not legacy
        and summary["format_versions"] == {"acs": 62, "dmcs": 62}
        and supports_command_zone(identity)
    ):
        raise ValueError(
            "A relay-only fan requires a release-62 zone and temporary occupancy totals."
        )
    if legacy and not zones:
        raise ValueError("Release 60 requires an assigned zone-state fan.")
    if zones:
        from .native_parallel_reheat import zone_coil

        physical, _ = zone_coil(
            app,
            graph,
            release=60 if legacy else 62,
            heat_proof="fan-command" if command_only else "fan-status",
        )
        if legacy and physical["valve"]["class_id"] != 251:
            raise ValueError("Release 60 requires a floating heating valve.")
    else:
        physical, _ = topology(app, graph)
    counters = current_guard(files)[1]
    points, saved = {}, {}
    if include_occupancy:
        zone = single(
            (
                r
                for r in app.records
                if r["class_id"] == 168 and app.reader.scalar(r, 2390) == "ZN-TOCC"
            ),
            "Expected one assigned temporary occupancy point.",
        )
        physical = {**physical, OCCUPANCY: zone}
        selector = app.reader.scalar(zone, 75)
        if not isinstance(selector, str) or not selector.startswith("binary-value,"):
            raise ValueError("Expected a binary temporary occupancy point.")
    expected = COMMAND_COUNTERS if command_only else classes(include_occupancy)
    for name, cid in expected.items():
        points[name] = app.reader.scalar(physical[name], 75)
        instance = int(ObjectIdentifier(points[name])[1])
        saved[name] = {}
        for field, pid in FIELDS.items():
            values = [
                row["value"]
                for row in counters
                if (row["class"], row["instance"], row["property"]) == (cid, instance, pid)
            ]
            if len(values) != 1:
                raise ValueError(f"Expected one saved fan total for {name} property {pid}.")
            saved[name][field] = values[0]
    return points, saved, sha(app.data)


def idle_timer_only(rows):
    """An explicitly selected, inactive zone has a zero saved timer and five matching totals."""
    if rows.keys() != classes(True).keys():
        return False
    zone = rows[OCCUPANCY]
    return (
        all(rows[name]["live"] == rows[name]["saved"] for name in POINTS)
        and zone["live"]["changes"] == zone["saved"]["changes"] > 0
        and zone["saved"]["seconds"] == 0 < zone["live"]["seconds"]
    )


def fan_cycles_only(rows):
    """The relay and proof completed cycles while both occupancy totals stayed put."""
    if rows.keys() != classes(True).keys():
        return False
    zone = rows[OCCUPANCY]
    if zone["live"] != zone["saved"]:
        return False
    command, proof = (rows[k] for k in ("fan_command", "fan_status"))
    count = command["live"]["changes"] - command["saved"]["changes"]
    return (
        count > 0
        and count % 2 == 0
        and proof["live"]["changes"] - proof["saved"]["changes"] == count
        and all(r["live"]["seconds"] > r["saved"]["seconds"] for r in (command, proof))
    )


def compare(points, saved, samples):
    rows = {}
    for name, obj in points.items():
        live = samples[-1][name]
        delta = {k: live[k] - saved[name][k] for k in FIELDS}
        rows[name] = {"object": obj, "saved": saved[name], "live": live, "delta": delta}
    if relay_only(points):
        if samples[0] != samples[1]:
            return rows, "unstable"
        return rows, "matched" if samples[-1] == saved else "diverged"
    command, proof = (rows[name]["delta"] for name in ("fan_command", "fan_status"))
    if samples[0] != samples[1]:
        status = "unstable"
    elif samples[-1] == saved:
        status = "matched"
    elif idle_timer_only(rows) or fan_cycles_only(rows):
        status = "live_ahead"
    elif (
        command["changes"] == proof["changes"] > 0
        and command["changes"] % 2 == 0
        and min(command["seconds"], proof["seconds"]) > 0
        and (
            OCCUPANCY not in rows
            or (
                rows[OCCUPANCY]["delta"]["changes"] > 0
                and rows[OCCUPANCY]["delta"]["changes"] % 2 == 0
                and rows[OCCUPANCY]["delta"]["seconds"] > 0
            )
        )
    ):
        status = "live_ahead"
    else:
        status = "diverged"
    return rows, status


def compare_capture(capture, files, points, saved, image, samples):
    """A single saved transition alone cannot prove a complete fan cycle.

    On an idle relay and contact the unmerged application can establish a
    third reference. Each must advance exactly once on BOTH sides of the
    retained sample and accumulate positive time over each interval.
    """
    rows, status = compare(points, saved, samples)
    result = binding(capture, image, rows, status, samples)
    if (
        status != "diverged"
        or rows.keys() != POINTS.keys()
        or not all(r["delta"]["changes"] == 1 and r["delta"]["seconds"] > 0 for r in rows.values())
    ):
        return result
    base = MoiIdentity(files[3])
    if base.reader.errors or base.summary()["format_versions"] != {"acs": 62, "dmcs": 62}:
        return result
    index = records(base)
    initial = {}
    for name, cid in POINTS.items():
        obj = points[name]
        record = index.get((cid << 22) | int(ObjectIdentifier(obj)[1]))
        if not record or base.reader.scalar(record, 75) != obj:
            return result
        start = {key: base.reader.scalar(record, pid) for key, pid in FIELDS.items()}
        if (
            any(type(v) is not int or not 0 <= v <= 0xFFFFFFFF for v in start.values())
            or any(
                (record["properties"][p].get("scalar") or {}).get("datatype") != "Unsigned"
                for p in FIELDS.values()
            )
            or saved[name]["changes"] - start["changes"] != 1
            or saved[name]["seconds"] <= start["seconds"]
        ):
            return result
        initial[name] = start
    return {
        **result,
        "status": "live_ahead",
        "saved_during_fan_cycle": {"application_sha256": sha(base.data), "initial": initial},
    }


def inactive_owner(priorities):
    """An idle input may restart with all priority slots released."""
    from .native_inactive_priority import priority_state

    occupied_slot = len(priorities) == 16 and getattr(priorities[-1], "_choice", None) != "null"
    return priority_state(priorities, verify_inactive_priority_16=occupied_slot)


async def read_station(native, session, identity, points):
    owner = None
    if (await native.identity(session, identity["device"]))[0] != identity or int(
        await native.path._read(session, identity["device"], "system-status")
    ) != 0:
        raise ValueError("Fan controller identity or operating state differs from the backup.")
    await fan_at_rest(native, session, points, command_only=relay_only(points))
    if OCCUPANCY in points:
        oid = points[OCCUPANCY]
        for pid, dtype, expected in (
            (75, ObjectIdentifier, ObjectIdentifier(oid)),
            (77, CharacterString, "ZN-TOCC"),
            (81, Boolean, False),
            (103, Enumerated, 0),
            (85, Enumerated, 0),
        ):
            if await native.input_atomic(session, oid, pid, dtype) != expected:
                raise ValueError("Temporary occupancy must be inactive and reliable.")
        flags = list(await native.path._read(session, oid, "status-flags"))
        if len(flags) != 4 or any(flags):
            raise ValueError("Check temporary occupancy status before preserving its totals.")
        priorities = list(await native.path._read(session, oid, "priority-array"))
        owner = inactive_owner(priorities)
    native.path._guard(session)
    if session.get("ignored_router_packets", 0):
        raise ValueError("The selected fan controller route changed during inspection.")
    return owner


async def sample_pair(native, session, identity, points):
    """Read both totals twice with identity, operation and fan-state checks around each pair."""
    samples = []
    owner = await read_station(native, session, identity, points)
    for _ in range(2):
        sample = {}
        for name, obj in points.items():
            sample[name] = {}
            for key, pid in FIELDS.items():
                value = int(await native.input_atomic(session, obj, pid, Unsigned))
                if not 0 <= value <= 4294967295:
                    raise ValueError("Invalid Unsigned32 fan total.")
                sample[name][key] = value
        samples.append(sample)
        if await read_station(native, session, identity, points) != owner:
            raise ValueError("Temporary occupancy command ownership changed during sampling.")
    return samples


def binding(capture, image, rows, status, samples):
    """Stable evidence excludes timestamps and individual read retries."""
    return {
        "profile": PROFILE,
        **(
            {"heat_proof": "fan-command", "physical_proof_verified": False}
            if relay_only(rows)
            else {}
        ),
        "target": capture["target"],
        "identity": capture["identity"],
        "capture_id": capture["id"],
        "snapshot_sha256": capture["evidence_sha256"],
        "effective_sha256": image,
        "status": status,
        "points": rows,
        "samples": samples,
        "scope": (
            "Fan and temporary occupancy counters only. A transfer requires a separate review."
            if OCCUPANCY in rows
            else "Retained and live fan counters only. A transfer requires a separate review."
        ),
        "authorizes_transfer": False,
        "device_writes": 0,
        "read_only": True,
    }


async def review(native, options):
    """Never retain an apply plan, enter backup mode or change either counter."""
    async with native.operation(options.operation_id, "inspect-parallel-fan-totals"):
        native.available(options)
        capture, files = native.check_capture(options)
        if capture["evidence_sha256"] != options.snapshot_sha256:
            raise ValueError("Reselect the original backup before reading fan totals.")
        identity = capture["identity"]
        points, saved, image = retained(
            files,
            identity,
            include_occupancy=options.include_occupancy,
            command_only=options.command_only,
        )
        missed = []
        async with native.path._path(options) as session:
            PropertyEvidence.pin(session, options.router)
            with preflight.scope(session, preflight.FAN_TOTALS, missed):
                samples = await sample_pair(native, session, identity, points)
        if native.check_capture(options) != (capture, files):
            raise ValueError("The retained controller capture changed while reading fan totals.")
        result = {
            **compare_capture(capture, files, points, saved, image, samples),
            "observed_at": utc(),
            "missed_reads": missed,
        }
        if result["status"] == "matched" and options.include_occupancy:
            result["unchanged_binding_sha256"] = seal(
                {k: v for k, v in result.items() if k not in ("observed_at", "missed_reads")}
            )
        if result["status"] == "live_ahead":
            # Time and individual read retries can differ on a second live observation.
            result["copy_binding_sha256"] = seal(
                {k: v for k, v in result.items() if k not in ("observed_at", "missed_reads")}
            )
        return {**result, "evidence_sha256": seal(result)}
