"""Read the deployed diagnostic by receipt. No backup mode, commands or transfer."""

import asyncio
import time
from contextlib import contextmanager
from typing import Literal

from pydantic import Field, StrictBool

from . import native_inline_activation as activation
from . import native_inline_monitor_transfer as monitor
from . import native_observation_reads as reads
from . import native_window_cadence as cadence
from . import native_window_log as history
from . import native_window_registers as retained
from . import native_window_stamps as stamps
from .application_store import utc
from .device_details import DeviceDetailsRequest
from .instance_method import IDENTITY_FIELDS
from .moi_identity import MoiIdentity, seal, sha
from .native_snapshot_restore import Identifier
from .native_window_evidence import compare_trace
from .property_evidence import PropertyEvidence


class ObserveWindow(DeviceDetailsRequest):
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    receipt_id: Identifier
    method: Literal["direct", "registers", "aligned", "controller-time"] = "direct"
    recover_missing_file_reply: StrictBool = False
    centered_registers: StrictBool = False
    late_samples: StrictBool = False
    airflow_indication: StrictBool = False
    clock_settling: StrictBool = False


async def compare_file(
    native, session, intent, limit, recovery, *, grouped=False, recovery_limit=1
):
    """Compare File 3 to the accepted receipt with a single operation-wide allowance."""
    options = {} if recovery is None else {"recovery": recovery}
    if recovery_limit != 1:
        if not grouped or recovery is None:
            raise ValueError("Multiple extra reads require a grouped observation with recovery.")
        options["recovery_limit"] = recovery_limit
    stored = await native.files.read(session, 3, chunk=min(limit - 64, 384), **options)
    if sha(MoiIdentity(stored).data) != intent["native_payload_sha256"]:
        if grouped:
            raise ValueError("Running program does not match the grouped receipt.")
        raise ValueError("The installed monitor no longer matches this receipt.")


def selected(native, options):
    record = native.storage.receipt(options.receipt_id)
    intent = record["intent"]
    result = record.get("latest_readback") or record.get("result") or {}
    graph = intent.get("compilation", {})
    probe = graph.get("window_probe", {})
    if (
        record["pending"]
        or intent["id"] != options.receipt_id
        or intent["change_kind"] != monitor.KIND
        or intent["target"] != native.target(options)
        or intent["identity"]["device"] != options.device
        or result.get("status") != "verified"
        or not result.get("operational")
        or result.get("system_status") != 0
        or result.get("native_sha256") != intent["native_payload_sha256"]
        or result.get("preservation", {}).get("native_graph_verified") is not True
        or probe.get("revision") != 2
        or probe.get("controls_outputs") is not False
        or probe.get("mode") not in ("airflow-edge", "clock-30", "airflow-30")
    ):
        raise ValueError("Select the verified completed-second monitor at its original target.")
    monitor.reconstruct(native, intent)
    return intent


def selection(graph):
    probe = graph["window_probe"]
    names = ["phase", "odd", "even_track", "odd_track", "sample"]
    if probe["mode"] != "airflow-edge":
        names.append("mean")
    points = {"clock": graph["clock_witness"], **{k: probe[k] for k in names}}
    if len(set(points.values())) != len(points) or not set(points.values()).issubset(
        graph["added_objects"]
    ):
        raise ValueError("The diagnostic requires distinct, newly allocated observations.")
    if probe["mode"] != "clock-30":
        flow = graph["points"]["flow"]
        if flow != probe["airflow_source"]["object"] or flow in graph["added_objects"]:
            raise ValueError("The airflow observation is not connected to the measured flow.")
        points["flow"] = flow
    # Do not deduplicate the two reads of the same countdown. They bracket
    # the values from a single ReadPropertyMultiple request.
    points["closing_clock"] = points["clock"]
    return {key: [obj, 85] for key, obj in points.items()}


@contextmanager
def identity_budget(session, intent, method, *, missed=None):
    """Keep slow station verification separate from the timing of actual samples."""
    if method != "controller-time":
        yield
        return
    device = intent["identity"]["device"]
    points = intent["compilation"]["points"]
    fields = ("object-identifier", *IDENTITY_FIELDS, "system-status", "last-restore-time")
    allowed = {(device, field) for field in fields}
    for key in ("pressure", "duct", "flow", "valve", "damper"):
        allowed.add((points[key], "object-name"))
    for key in ("valve", "damper"):
        for prop in ("device-type", "priority-array"):
            allowed.add((points[key], prop))
    with identity_properties(session, allowed, missed):
        yield


@contextmanager
def closing_identity(session, device, missed):
    """Limit post-backup retries to standard identity properties on the selected device."""
    allowed = {(device, prop) for prop in ("object-identifier", *IDENTITY_FIELDS)}
    with identity_properties(session, allowed, missed):
        yield


@contextmanager
def identity_properties(session, allowed, missed):
    missing = object()
    previous = session.get("slow_identity_properties", missing)
    original = session.get("observation_identity_misses", missing)
    session["slow_identity_properties"] = frozenset(allowed)
    session["observation_identity_misses"] = missed
    try:
        yield
    finally:
        if original is missing:
            session.pop("observation_identity_misses", None)
        else:
            session["observation_identity_misses"] = original
        if previous is missing:
            session.pop("slow_identity_properties", None)
        else:
            session["slow_identity_properties"] = previous


async def identity(native, session, intent):
    expected = intent["identity"]
    device = expected["device"]
    if (await native.identity(session, device))[0] != expected:
        raise ValueError("The running monitor identity changed.")
    await monitor.operating_state(
        native, session, expected, intent["compilation"], clock_monitor=True
    )
    stamp = await native.path._read(session, device, "last-restore-time")
    restored = getattr(stamp, "dateTime", None)
    if restored is None or restored.is_special:
        raise ValueError("The controller does not report a specific restore time.")
    return str(stamp)


async def trace(native, session, selectors):
    start = time.monotonic()
    observations = []
    for _ in range(160):
        requested = time.monotonic() - start
        if requested >= 105:
            break
        values = await activation.sample(native, session, {"selectors": selectors})
        received = time.monotonic() - start
        observations.append({"requested": requested, "received": received, **values})
        # Leave a pause even on a slow link. Never send a burst to catch up.
        await asyncio.sleep(max(0.15, 0.65 - (received - requested)))
    return observations


async def trace_registers(
    native, session, mode, selectors, registers, *, calibration=None, timing=None
):
    start = time.monotonic()
    observations = []
    hint = None
    centered = timing is not None and timing.get("register_layout") == "centered"
    settling = bool(timing and timing.get("profile") == stamps.CLOCK_SETTLING)
    bounded = bool(timing and timing.get("profile") == stamps.INDICATION) or settling
    plan = (
        cadence.Cadence(controller_time=timing is not None, bounded_countdown=bounded)
        if calibration is not None
        else None
    )
    clock = (
        stamps.Clock(
            target_rollover=centered,
            late="late_check" in timing or settling,
            indication=bounded,
        )
        if timing is not None
        else None
    )
    if clock is not None and plan is None:
        raise ValueError("Controller timing requires initial clock observations.")
    missed = [] if bounded else None
    for i in range(retained.MAX_REQUESTS):
        aligning = plan is not None and i < cadence.CALIBRATION
        lookup = (
            {k: selectors[k] for k in ("clock", "closing_clock")}
            if aligning
            else retained.request(selectors, registers, hint, centered=centered)
        )
        requested = time.monotonic() - start
        if requested >= retained.MAX_SECONDS or i + len(missed or ()) >= retained.MAX_REQUESTS:
            break
        recovered = False
        if clock is not None:
            if missed is None:
                values, bracket = await stamps.sample(native, session, timing["device"], lookup)
            else:
                previous = len(missed)
                requested, (values, bracket) = await reads.poll(
                    native,
                    session,
                    missed,
                    i,
                    lambda lookup=lookup: stamps.sample(native, session, timing["device"], lookup),
                    lambda: time.monotonic() - start,
                    deadline=retained.MAX_SECONDS,
                    limit=retained.MAX_REQUESTS,
                )
                if len(missed) != previous:
                    recovered = True
                    timing["missed_polls"] = missed
            timing["bounds"].append(bracket)
        else:
            values = await activation.sample(native, session, {"selectors": lookup})
        received = time.monotonic() - start
        row = {"requested": requested, "received": received, **values}
        if plan is not None:
            plan.add(row, calibrating=aligning, recovered=recovered)
        if clock is not None:
            clock.add(row, bracket, calibration=aligning, recovered=recovered)
        if aligning:
            calibration.append(row)
            if clock is not None:
                await asyncio.sleep(clock.delay(calibrating=len(calibration) < cadence.CALIBRATION))
                continue
            delay = (
                plan.delay(allow_pair=False)
                if len(calibration) == cadence.CALIBRATION
                else plan.calibrate(received - requested)
            )
            await asyncio.sleep(delay)
            continue
        observations.append(row)
        hint = retained.countdown(values["closing_clock"])
        if len(observations) % 20 == 0 and received >= 65:
            outcome = (
                retained.compare(mode, observations, selectors, registers)
                if clock is None
                else stamps.compare(
                    mode, observations, selectors, registers, calibration, timing, timing["device"]
                )
            )
            if outcome["status"] != "inconclusive":
                break
        if clock is not None:
            await asyncio.sleep(clock.delay())
            continue
        await asyncio.sleep(
            plan.delay(allow_pair=True)
            if plan is not None
            else max(0.15, 0.65 - (received - requested))
        )
    if plan is not None:
        cadence.validate(
            calibration,
            observations,
            missed=missed,
            controller_time=timing is not None,
            bounded_countdown=bounded,
        )
    return observations


async def observe(native, options):
    async with native.operation(options.operation_id, "observe-sampling-window"):
        native.available(options)
        intent = selected(native, options)
        selectors = selection(intent["compilation"])
        mode = intent["compilation"]["window_probe"]["mode"]
        extended = options.method in ("registers", "aligned", "controller-time")
        timing = stamps.prepare(options, mode)
        calibration = [] if options.method in ("aligned", "controller-time") else None
        registers = retained.slots(intent["compilation"]) if extended else None
        attempt = history.begin(native.storage, intent["id"])
        lost = [] if options.airflow_indication or options.clock_settling else None
        async with native.path._path(options) as session:
            PropertyEvidence.pin(session, options.router)
            native.phase("verify-monitor-before-sampling")
            with identity_budget(session, intent, options.method, missed=lost):
                restart = await identity(native, session, intent)
            native.phase("compare-running-file")
            limit = int(
                await native.path._read(session, options.device, "max-apdu-length-accepted")
            )
            if not 128 <= limit <= 65535:
                raise ValueError("Unsupported application read size.")
            if extended and limit < 480:
                raise ValueError("The extended read requires a full sampling response.")
            recovery = [] if options.recover_missing_file_reply else None
            await compare_file(native, session, intent, limit, recovery)
            native.phase("observe-sampling-window")
            started = utc()
            if extended:
                rows = await trace_registers(
                    native,
                    session,
                    mode,
                    selectors,
                    registers,
                    calibration=calibration,
                    timing=timing,
                )
            else:
                rows = await trace(native, session, selectors)
            native.phase("verify-monitor-after-sampling")
            with identity_budget(session, intent, options.method, missed=lost):
                if await identity(native, session, intent) != restart:
                    raise ValueError("The controller restarted during the sampling check.")
            native.phase("compare-elapsed-history")
            evidence = {
                "profile": retained.PROFILE if extended else "native-completed-second-readback/1",
                "receipt_id": options.receipt_id,
                "target": intent["target"],
                "identity": intent["identity"],
                "native_sha256": intent["native_payload_sha256"],
                "started_at": started,
                "finished_at": utc(),
                "last_restore_time": restart,
                "read_only": True,
                "selectors": selectors,
                "observations": rows,
                "comparison": (
                    stamps.compare(
                        mode, rows, selectors, registers, calibration, timing, options.device
                    )
                    if timing is not None
                    else retained.compare(mode, rows, selectors, registers)
                    if extended
                    else compare_trace(mode, rows)
                ),
                "authorizes_transfer": False,
            }
            if extended:
                evidence["registers"] = registers
            if calibration is not None:
                evidence["clock_alignment"] = calibration
            if timing is not None:
                evidence["controller_time"] = timing
            if recovery is not None:
                evidence["file_read_recovery"] = recovery
            if lost:
                evidence["missed_identity_reads"] = lost
            proof = {**evidence, "evidence_sha256": seal(evidence)}
            history.finish(native.storage, attempt, proof)
            return proof
