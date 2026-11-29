"""Review a local occupancy fallback against a retained program and verify native persistence."""

import asyncio
import secrets
import sqlite3
import time
from typing import Literal

from bacpypes3.object import FileObject, MultiStateValueObject
from bacpypes3.primitivedata import ObjectIdentifier, PropertyIdentifier, Unsigned
from fastapi import APIRouter
from pydantic import Field

from . import native_occupancy_default as native
from . import occupancy_elapsed_time
from .application_wire import ApplicationWire
from .device_details import DeviceDetailsRequest
from .moi_application import _list, _structs
from .moi_identity import MoiIdentity, seal, sha
from .property_evidence import PropertyEvidence, ReadBudget
from .saved_device_assignment import assigned_application, supported_assignment

KIND = "occupancy-default"
PROFILE = "native-occupancy-default/1"


class Operation(DeviceDetailsRequest):
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")


class Review(Operation):
    capture_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    snapshot_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    desired: Literal["Occupied", "Unoccupied"]


class Apply(Operation):
    token: str = Field(min_length=16, max_length=80)
    review_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirm: Literal[True]


class Verify(Operation):
    receipt_id: str = Field(pattern=r"^[0-9a-f]{32}$")


def schedule_input(data, binding):
    image = MoiIdentity(data)
    parent = binding["reference"].rsplit(".", 1)[0]
    activity = image.reader.records.get(parent)
    if (
        not activity
        or activity["class_id"] not in (536, 575)
        or not {3375, 3118} <= activity["properties"].keys()
    ):
        raise ValueError("Cannot identify the occupancy module's containing activity and wires.")
    props = activity["properties"]
    ids = _list(props[3375]["tags"], ObjectIdentifier)
    wires = _structs(props[3118]["tags"], (Unsigned,) * 4)
    module = ObjectIdentifier(binding["module"])
    if len(ids) > 512 or len(wires) > 4096 or ids.count(module) != 1:
        raise ValueError("The native activity has an ambiguous occupancy module.")
    owner = ids.index(module)
    sources = []
    for source, source_port, target, target_port in wires:
        if (
            int(source) >= len(ids)
            or int(target) >= len(ids)
            or max(source_port, target_port) > 65535
        ):
            raise ValueError("A native occupancy activity wire is outside its block or port range.")
        if target != owner:
            continue
        if target_port == native.DEFAULT:
            raise ValueError(
                "The application drives the default from another block. Review that logic first."
            )
        if target_port == 50208:
            sources.append(ids[int(source)])
    if len(sources) != 1:
        raise ValueError("Could not identify one schedule input in the captured occupancy logic.")

    def record_for(oid):
        reference = f"{parent}.{int(oid[0])}_{int(oid[1])}"
        record = image.reader.records.get(reference)
        if ids.count(oid) != 1 or not record or image.reader.scalar(record, 75) != str(oid):
            raise ValueError("An occupancy source has an ambiguous program identity.")
        return record

    oid = sources[0]
    record = record_for(oid)
    if record["class_id"] == 536:
        stage = ids.index(oid)
        candidates = [
            ids[int(source)]
            for source, _, target, _ in wires
            if target == stage and int(ids[int(source)][0]) == 19
        ]
        if len(candidates) != 1:
            raise ValueError(
                "Could not isolate the scheduled network input to the occupancy activity."
            )
        oid = candidates[0]
        record = record_for(oid)
        if image.reader.scalar(record, 2390) != "OCC-SCHEDULE":
            raise ValueError("The occupancy activity does not identify a scheduled network input.")
    name = image.reader.scalar(record, 2390)
    if int(oid[0]) != 19 or record["class_id"] != 528 or not isinstance(name, str) or not name:
        raise ValueError("The connected schedule source is not a named multistate input.")
    return {"object": str(oid), "name": name}


async def settings(service, session, point):
    path = service.path
    reader, budget = ApplicationWire(path).reader, ReadBudget(max_requests=12)
    obj = point["object"]
    grouped = await native.read_property_group(
        session,
        [(obj, MultiStateValueObject, (75, 77, 81, 103, 110, 104, 87))],
        service.files.ordinary_read_exchange,
    )
    remaining_retries = 2

    async def prop(number):
        nonlocal remaining_retries
        if grouped is not None:
            return grouped[obj, number]
        while True:
            value, proof = await reader.read(
                session,
                budget,
                obj,
                number,
                MultiStateValueObject,
                timeout=path.timeout,
                request_gap=path.request_gap,
            )
            if proof["status"] != "timeout" or remaining_retries == 0:
                break
            remaining_retries -= 1
            await asyncio.sleep(0.5)
        if proof["status"] != "ok":
            raise ValueError(f"Could not read schedule input property {number}: {proof['status']}.")
        return value

    if (
        str(await prop(75)) != point["object"]
        or str(await prop(77)) != point["name"]
        or bool(await prop(81))
        or int(await prop(103)) != 0
    ):
        raise ValueError("The schedule input identity or quality differs.")
    labels = [str(v) for v in await prop(110)]
    fallback = int(await prop(104))
    slots = []
    for item in await prop(87):
        if item._choice == "null":
            slots.append(None)
        elif item._choice == "unsigned" and 1 <= int(item.unsigned) <= len(labels):
            slots.append(int(item.unsigned))
        else:
            raise ValueError("The schedule priority array has an unsupported state.")
    if not 1 <= fallback <= len(labels) or len(slots) != 16:
        raise ValueError("The schedule fallback or priority array is incomplete.")
    return {**point, "labels": labels, "fallback": fallback, "priorities": slots}


async def ordinary_files(service, session, device):
    apdu = int(await service.path._read(session, device, "max-apdu-length-accepted"))
    if not 128 <= apdu <= 65535:
        raise ValueError("The controller did not return its supported APDU size.")
    if int(await service.path._read(session, device, "system-status")) != 0:
        raise ValueError("The controller is not operational.")
    chunk = min(416, apdu - 64)

    names = ("object-identifier", "file-type", "file-size", "modification-date")
    fields = tuple(PropertyIdentifier(name) for name in names)
    native_files = (3, 11, 12)
    groups = [(f"file,{i}", FileObject, fields) for i in native_files]

    async def directory():
        grouped = (
            await native.read_property_group(session, groups, service.files.ordinary_read_exchange)
            if apdu >= 480
            else None
        )
        entries = {}
        for i in native_files:
            obj = f"file,{i}"
            values = (
                [grouped[obj, prop] for prop in fields]
                if grouped is not None
                else [await service.path._read(session, obj, name) for name in names]
            )
            if str(values[0]) != obj or not 0 < int(values[2]) <= 2 * 1024 * 1024:
                raise ValueError("Ordinary native File identity or size is invalid.")
            if i == 3 and str(values[1]).lower() not in (".moi", ".moz"):
                raise ValueError("The source does not expose a supported native application File.")
            entries[i] = tuple(str(v) for v in values)
        return entries

    initial = await directory()

    async def contents(i):
        size = int(initial[i][2])
        extra_reads = min(12, 3 + size // (16 * chunk))
        return await service.files.read(
            session, i, chunk=chunk, read_retries=extra_reads, slow_read=True
        )

    files = {i: await contents(i) for i in initial}
    for i in initial:
        if len(files[i]) != int(initial[i][2]):
            raise ValueError("The native File changed during capture.")
    for i in (11, 12):
        if await contents(i) != files[i]:
            raise ValueError("Saved settings changed during the ordinary File read.")
    if await directory() != initial:
        raise ValueError("The native File directory changed during capture.")
    return files


def binding_for_capture(files, identity, *, source_identity_matches):
    binding = native.program_binding(files[3])
    if not source_identity_matches:
        data = assigned_application(files, identity)
        effective = native.program_binding(data)
        if any(
            binding[key] != effective[key] for key in ("module", "reference", "output", "formats")
        ) or schedule_input(files[3], binding) != schedule_input(data, effective):
            raise ValueError("Saved settings changed the occupancy module or its schedule wiring.")
        binding = {
            **binding,
            "device": effective["device"],
            "name": effective["name"],
            "model": effective["model"],
        }
    if (
        binding["device"] != identity["device"]
        or binding["name"] != identity["object-name"]
        or binding["model"] != identity["model-name"]
    ):
        raise ValueError("The retained program and captured device identity differ.")
    return binding


class OccupancyCommissioning:
    def __init__(self, service):
        self.service = service

    def captures(self, options):
        s = self.service
        target = s.target(options)
        captures = [
            {
                "capture_id": row["id"],
                "snapshot_sha256": row["evidence_sha256"],
                "captured_at": row["captured_at"],
            }
            for row in s.storage.captures()
            if row["target"] == target
            and row["device"] == options.device
            and row["connector_config"] == s.bacnet.config
            and (
                row.get("source_identity_matches")
                or supported_assignment(row.get("application") or {}, row["identity"])
            )
        ]
        receipts = [
            {
                "id": r["intent"]["id"],
                "pending": r["pending"],
                "created_at": r["intent"]["created_at"],
            }
            for r in s.storage.receipts(include_events=False)
            if r["intent"].get("operation_profile") == PROFILE
            and r["intent"]["target"] == target
            and r["intent"]["identity"]["device"] == options.device
        ]
        return {"captures": captures, "receipts": receipts}

    def source(self, options):
        record, files = self.service.capture_on_route(options)
        if record["evidence_sha256"] != options.snapshot_sha256:
            raise ValueError("The selected backup no longer matches its reviewed fingerprint.")
        identity = record["identity"]
        if identity["device"] != options.device:
            raise ValueError("The responding controller differs from the captured Device.")
        binding = binding_for_capture(
            files, identity, source_identity_matches=record.get("source_identity_matches") is True
        )
        return record, files, binding

    async def review(self, options):
        s = self.service
        async with s.operation(options.operation_id, KIND):
            s.available(options)
            record, files, binding = self.source(options)
            point = schedule_input(files[3], binding)
            firmware = record["identity"]["firmware-revision"]
            async with s.path._path(options) as session:
                PropertyEvidence.pin(session, options.router)
                if await ordinary_files(s, session, options.device) != files:
                    raise ValueError(
                        "Capture the current controller application and saved settings, then review again."
                    )
                states = await native.observe(
                    s.path, session, binding, firmware, exchange=s.files.ordinary_read_exchange
                )
                schedule = await settings(s, session, point)
                expected = native.STATES[native.saved_setting(files, binding)["code"]]
                if states["default"] != expected:
                    raise ValueError("Live and saved local occupancy defaults disagree.")
                body = {
                    "operation_profile": PROFILE,
                    "receipt_id": secrets.token_hex(16),
                    "can_apply": expected != options.desired,
                    "change_kind": KIND,
                    "target": s.target(options),
                    "identity": record["identity"],
                    "capture_id": record["id"],
                    "snapshot_sha256": record["evidence_sha256"],
                    "binding": binding,
                    "states": states,
                    "schedule": schedule,
                    "desired": options.desired,
                    "connector_config": session["config"],
                }
                if expected == options.desired:
                    return {**body, "status": "already_configured"}
                if expected not in native.STATES[:2]:
                    raise ValueError("The existing default uses another occupancy mode.")
                counter = await occupancy_elapsed_time.baseline(s, session, files)
                if counter is not None:
                    body["elapsed_active_time_review"] = counter
                return {
                    **s.retain_plan(body, options, session["app"], session["config"]),
                    "status": "reviewed",
                }

    async def apply(self, options):
        s = self.service
        async with s.operation(options.operation_id, KIND):
            plan = s.plans.pop(options.token, None)
            if not plan or plan["body"].get("operation_profile") != PROFILE:
                raise ValueError("Review the local occupancy default on the selected controller.")
            body, source = plan["body"], plan["options"]
            if (
                s.target(options) != body["target"]
                or options.device != body["identity"]["device"]
                or options.review_sha256 != plan["digest"]
                or seal(body) != plan["digest"]
                or options.operation_id != plan["operation_id"]
                or time.monotonic() >= plan["expires"]
                or plan["app"] is not s.bacnet.require()
                or plan["config"] != s.bacnet.config
                or plan["credentials_digest"] != seal(s.credentials.get())
            ):
                raise ValueError("Controller, interface or review changed. Review the edit again.")
            s.available(options)
            _, before, binding = self.source(source)
            receipt_id, intent = body["receipt_id"], None
            async with s.path._path(options) as session:
                PropertyEvidence.pin(session, options.router)
                point = {k: body["schedule"][k] for k in ("object", "name")}
                if (
                    await ordinary_files(s, session, options.device) != before
                    or await settings(s, session, point) != body["schedule"]
                ):
                    raise ValueError("Saved program or schedule commands changed after review.")

                def dispatch(_):
                    nonlocal intent
                    if time.monotonic() >= plan["expires"]:
                        raise ValueError("The reviewed occupancy edit expired before dispatch.")
                    instance = int(options.device.split(",")[1])
                    intent = s.storage.intent(
                        {
                            **body,
                            "id": receipt_id,
                            "operation_id": options.operation_id,
                            "review_sha256": plan["digest"],
                            "old_instance": instance,
                            "new_instance": instance,
                        }
                    )

                try:
                    response = await native.write_reviewed(
                        s.path,
                        session,
                        binding,
                        body["identity"]["firmware-revision"],
                        body["states"],
                        body["desired"],
                        before_send=dispatch,
                        read_exchange=s.files.ordinary_read_exchange,
                    )
                    s.storage.event(receipt_id, "property-response", response)
                    if response["rejected"]:
                        outcome = {
                            "status": "rejected",
                            "may_have_applied": False,
                            "reason": response["reason"],
                        }
                    else:
                        outcome = await self.readback(session, body, before, binding)
                except (
                    ValueError,
                    OSError,
                    TimeoutError,
                    sqlite3.Error,
                    asyncio.CancelledError,
                ) as exc:
                    if intent is None:
                        raise
                    outcome = {
                        "status": "unknown",
                        "may_have_applied": True,
                        "reason": str(exc)[:480] or "Readback was interrupted.",
                    }
                return s.storage.finish(
                    receipt_id, {**outcome, "intent_sha256": intent["evidence_sha256"]}
                )

    async def readback(self, session, body, before, binding):
        s = self.service
        firmware = body["identity"]["firmware-revision"]
        after = await ordinary_files(s, session, body["identity"]["device"])
        states = await native.observe(
            s.path, session, binding, firmware, exchange=s.files.ordinary_read_exchange
        )
        point = {k: body["schedule"][k] for k in ("object", "name")}
        schedule = await settings(s, session, point)
        if schedule != body["schedule"]:
            raise ValueError(
                "Schedule configuration or command priorities changed during commissioning."
            )
        if after == before and states["default"] == body["states"]["default"]:
            return {
                "status": "original_observed",
                "may_have_applied": True,
                "states": states,
                "schedule": schedule,
            }
        if states["default"] != body["desired"]:
            raise ValueError("The live and saved default disagree at readback.")
        desired = native.STATES.index(body["desired"])
        try:
            proof = native.verify_saved_change(before, after, binding, desired)
        except native.OtherSavedChanges:
            counter = body.get("elapsed_active_time_review") or {}
            if counter.get("status") != "observed":
                raise
            proof = await occupancy_elapsed_time.verify(
                s, session, before, after, binding, desired, counter
            )
        return {
            "status": "verified",
            "may_have_applied": True,
            "preservation": proof,
            "states": states,
            "schedule": schedule,
            "readback_file_sha256": {str(i): sha(v) for i, v in after.items()},
        }

    async def verify(self, options):
        s = self.service
        receipt = s.storage.receipt(options.receipt_id)
        body = receipt["intent"]
        if (
            body.get("operation_profile") != PROFILE
            or body["target"] != s.target(options)
            or body["identity"]["device"] != options.device
        ):
            raise ValueError("Select the original controller and occupancy receipt for readback.")
        reviewed = Review(
            **options.model_dump(exclude={"receipt_id"}),
            capture_id=body["capture_id"],
            snapshot_sha256=body["snapshot_sha256"],
            desired=body["desired"],
        )
        async with s.operation(options.operation_id, "occupancy-default-readback"):
            s.instances._endpoint(options, s.bacnet.require())
            _, original, binding = self.source(reviewed)
            async with s.path._path(options) as session:
                PropertyEvidence.pin(session, options.router)
                try:
                    result = await self.readback(session, body, original, binding)
                except (ValueError, OSError, TimeoutError) as exc:
                    result = {
                        "status": "unknown",
                        "may_have_applied": True,
                        "reason": str(exc)[:480],
                    }
                return s.storage.resolve(options.receipt_id, result)


def occupancy_router(commission):
    router = APIRouter(prefix="/occupancy-default")

    @router.post("/captures")
    def captures(body: DeviceDetailsRequest):
        return commission.captures(body)

    @router.post("/review")
    async def review(body: Review):
        return await commission.review(body)

    @router.post("/apply")
    async def apply(body: Apply):
        return await commission.apply(body)

    @router.post("/verify")
    async def verify(body: Verify):
        return await commission.verify(body)

    return router
