"""Read the deployed diagnostic by receipt. No backup mode, commands or transfer."""

import asyncio
import time

from pydantic import Field

from . import native_inline_activation as activation
from . import native_inline_monitor_transfer as monitor
from . import native_window_log as history
from .application_store import utc
from .device_details import DeviceDetailsRequest
from .moi_identity import MoiIdentity, seal, sha
from .native_snapshot_restore import Identifier
from .native_window_evidence import compare_trace
from .property_evidence import PropertyEvidence


class ObserveWindow(DeviceDetailsRequest):
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    receipt_id: Identifier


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


async def observe(native, options):
    async with native.operation(options.operation_id, "observe-sampling-window"):
        native.available(options)
        intent = selected(native, options)
        selectors = selection(intent["compilation"])
        mode = intent["compilation"]["window_probe"]["mode"]
        attempt = history.begin(native.storage, intent["id"])
        async with native.path._path(options) as session:
            PropertyEvidence.pin(session, options.router)
            restart = await identity(native, session, intent)
            native.phase("compare-running-file")
            limit = int(
                await native.path._read(session, options.device, "max-apdu-length-accepted")
            )
            if not 128 <= limit <= 65535:
                raise ValueError("Unsupported application read size.")
            stored = await native.files.read(session, 3, chunk=min(limit - 64, 384))
            if sha(MoiIdentity(stored).data) != intent["native_payload_sha256"]:
                raise ValueError("The installed monitor no longer matches this receipt.")
            native.phase("observe-sampling-window")
            started = utc()
            rows = await trace(native, session, selectors)
            if await identity(native, session, intent) != restart:
                raise ValueError("The controller restarted during the sampling check.")
            native.phase("compare-elapsed-history")
            evidence = {
                "profile": "native-completed-second-readback/1",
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
                "comparison": compare_trace(mode, rows),
                "authorizes_transfer": False,
            }
            proof = {**evidence, "evidence_sha256": seal(evidence)}
            history.finish(native.storage, attempt, proof)
            return proof
