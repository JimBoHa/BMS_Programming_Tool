"""Read a parallel fan's live runtime counters against one exact retained application."""

from bacpypes3.primitivedata import ObjectIdentifier, Unsigned
from pydantic import Field

from . import native_preflight_reads as preflight
from .application_store import utc
from .device_details import DeviceDetailsRequest
from .moi_identity import seal, sha
from .native_inline_monitor import FIRMWARE, MODELS, single
from .native_parallel_observation import fan_at_rest
from .native_parallel_reheat import topology
from .native_snapshot_restore import Hash, Identifier, current_guard, merged
from .property_evidence import PropertyEvidence

PROFILE = "native-parallel-fan-totals/1"
FIELDS = {"changes": 15, "seconds": 33}
POINTS = {"fan_command": 239, "fan_status": 242}


class FanTotalsReview(DeviceDetailsRequest):
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    capture_id: Identifier
    snapshot_sha256: Hash


def retained(files, identity):
    _, app, *_ = merged(files)
    summary = app.summary()
    if (
        identity["model-name"] not in MODELS
        or identity["firmware-revision"] not in (FIRMWARE, "6.2.2.6")
        or summary["name"] != identity["object-name"]
        or summary["model"] != identity["model-name"]
        or str(ObjectIdentifier((8, app.instance))) != identity["device"]
    ):
        raise ValueError("Select the exact release-62 fan controller used for this backup.")
    root = single((r for r in app.records if r["class_id"] == 575), "Expected one root.")
    graph = app.reader.diagram(app.reader.scalar(root, 32527), retained_activity_refs=True)
    physical, _ = topology(app, graph)
    counters = current_guard(files)[1]
    points, saved = {}, {}
    for name, cid in POINTS.items():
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


def compare(points, saved, samples):
    rows = {}
    for name, obj in points.items():
        live = samples[-1][name]
        delta = {k: live[k] - saved[name][k] for k in FIELDS}
        rows[name] = {"object": obj, "saved": saved[name], "live": live, "delta": delta}
    command, proof = (rows[name]["delta"] for name in ("fan_command", "fan_status"))
    if samples[0] != samples[1]:
        status = "unstable"
    elif samples[-1] == saved:
        status = "matched"
    elif (
        command["changes"] == proof["changes"] > 0
        and command["changes"] % 2 == 0
        and min(command["seconds"], proof["seconds"]) > 0
    ):
        status = "live_ahead"
    else:
        status = "diverged"
    return rows, status


async def read_station(native, session, identity, points):
    if (await native.identity(session, identity["device"]))[0] != identity or int(
        await native.path._read(session, identity["device"], "system-status")
    ) != 0:
        raise ValueError("Fan controller identity or operating state differs from the backup.")
    await fan_at_rest(native, session, points)
    native.path._guard(session)
    if session.get("ignored_router_packets", 0):
        raise ValueError("The selected fan controller route changed during inspection.")


async def sample_pair(native, session, identity, points):
    """Read both totals twice with identity, operation and fan-state checks around each pair."""
    samples = []
    await read_station(native, session, identity, points)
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
        await read_station(native, session, identity, points)
    return samples


def binding(capture, image, rows, status, samples):
    """Stable evidence excludes timestamps and individual read retries."""
    return {
        "profile": PROFILE,
        "target": capture["target"],
        "identity": capture["identity"],
        "capture_id": capture["id"],
        "snapshot_sha256": capture["evidence_sha256"],
        "effective_sha256": image,
        "status": status,
        "points": rows,
        "samples": samples,
        "scope": "Retained and live fan counters only. A transfer requires a separate review.",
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
        points, saved, image = retained(files, identity)
        missed = []
        async with native.path._path(options) as session:
            PropertyEvidence.pin(session, options.router)
            with preflight.scope(session, preflight.FAN_TOTALS, missed):
                samples = await sample_pair(native, session, identity, points)
        if native.check_capture(options) != (capture, files):
            raise ValueError("The retained controller capture changed while reading fan totals.")
        rows, status = compare(points, saved, samples)
        result = {
            **binding(capture, image, rows, status, samples),
            "observed_at": utc(),
            "missed_reads": missed,
        }
        if status == "live_ahead":
            # Time and individual read retries can differ on a second live observation.
            result["copy_binding_sha256"] = seal(
                {k: v for k, v in result.items() if k not in ("observed_at", "missed_reads")}
            )
        return {**result, "evidence_sha256": seal(result)}
