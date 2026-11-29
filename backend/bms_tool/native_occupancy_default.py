"""Commission the native Occupancy Mode Determination default without occupying a schedule slot."""

import asyncio
from itertools import pairwise

from bacpypes3.apdu import (
    ErrorRejectAbortNack,
    ReadPropertyMultipleACK,
    ReadPropertyMultipleRequest,
    SimpleAckPDU,
    WritePropertyRequest,
)
from bacpypes3.basetypes import PropertyReference, ReadAccessSpecification
from bacpypes3.errors import RejectException
from bacpypes3.object import DeviceObject, MultiStateValueObject
from bacpypes3.pdu import Address
from bacpypes3.primitivedata import Boolean, CharacterString, Enumerated, ObjectIdentifier

from .application_wire import ApplicationWire
from .bacnet_exchange import confirmed_exchange
from .moi_identity import MoiIdentity
from .moi_parameters import STORAGE, _superseded_description
from .mstp import header_crc
from .property_evidence import PropertyEvidence, ReadBudget
from .saved_output_restore import output_restore_pair
from .saved_parameter_pair import retained_pair

DEFAULT = 3111
BYPASS_TIMER = 3132
MODULE_CLASS = 524
STATES = ("Occupied", "Unoccupied", "Bypass", "Standby")
INPUTS = {
    "bypass": (3110, ("Inactive", "Active")),
    "default": (DEFAULT, STATES),
    "override": (3112, ("Occupied", "Unoccupied", "Bypass", "Standby", "Not Set")),
    "effective": (50032, STATES),
    "schedule": (50208, ("Occupied", "Unoccupied", "Standby", "Not Set")),
    "sensor": (50209, ("Occupied", "Unoccupied", "Not Set")),
}


def program_binding(application):
    image = MoiIdentity(application)
    scalar = image.reader.scalar
    outputs = [r for r in image.records if r["class_id"] == 529 and scalar(r, 2390) == "EFF-OCC"]
    if len(outputs) != 1:
        raise ValueError("An unambiguous effective occupancy output is required.")
    output = outputs[0]
    out = ObjectIdentifier(scalar(output, 75))
    path = scalar(output, 32527)
    if int(out[0]) != 19 or not isinstance(path, str) or "." not in path:
        raise ValueError("The effective occupancy output has no native module reference.")
    parent = path.rsplit(".", 1)[0]
    modules = [r for r in image.records if scalar(r, 32527) == parent]
    if len(modules) != 1 or modules[0]["class_id"] != MODULE_CLASS:
        raise ValueError(
            "The effective output does not belong to one occupancy determination module."
        )
    module = modules[0]
    oid = ObjectIdentifier(scalar(module, 75))
    header = int.from_bytes(image.data[module["offset"] + 6 : module["offset"] + 10], "big")
    if int(oid[0]) != MODULE_CLASS or header != MODULE_CLASS << 22 | int(oid[1]):
        raise ValueError("Occupancy module header and declared identifier differ.")
    value = 0  # Manufacturer default for an omitted Default Occupancy.
    if DEFAULT in module["properties"]:
        field = module["properties"][DEFAULT].get("scalar") or {}
        value = field.get("value")
        if (
            field.get("datatype") != "Enumerated"
            or type(value) is not int
            or value not in range(len(STATES))
        ):
            raise ValueError("Unknown occupancy default in the captured program.")
    summary = image.summary()
    return {
        "device": str(ObjectIdentifier((8, image.instance))),
        "name": summary["name"],
        "model": summary["model"],
        "formats": summary["format_versions"],
        "module": str(oid),
        "reference": parent,
        "output": str(out),
        "application_default": value,
        "application_sha256": image.source_sha256,
    }


def directory_rows(static):
    offset = 0
    while offset < len(static):
        size = int.from_bytes(static[offset : offset + 2], "big")
        if size < 14 or offset + size > len(static):
            raise ValueError("Invalid saved directory framing.")
        yield offset, static[offset : offset + size]
        offset += size


def saved_setting(files, binding):
    """Locate the selected persisted enum in the controller's own directory; never serialize a replacement."""
    static, dynamic = files[11], files[12]
    oid = ObjectIdentifier(binding["module"])
    selector = ((int(oid[0]) << 22) | int(oid[1])).to_bytes(4, "big") + DEFAULT.to_bytes(2, "big")
    selected = None
    spans = []
    for offset, entry in directory_rows(static):
        size = len(entry)
        flags, datatype = entry[8:10]
        if flags in (0x27, 0x67, 0x6F, 0xEF):
            if size != 16 or datatype not in STORAGE:
                raise ValueError("Unsupported dynamic parameter framing or datatype.")
            start = int.from_bytes(entry[12:14], "big")
            end = start + STORAGE[datatype][0] + 1
            if end > len(dynamic):
                raise ValueError("Saved directory points outside the captured values.")
            spans.append((start, end))
        elif flags == 0x0F and datatype == 7:
            native_class = int.from_bytes(entry[10:12], "big")
            image, owner, inactive, active = retained_pair(
                files[3], static, offset, native_class, 7
            )
            _superseded_description(image, owner, inactive, active, supported_classes=(526, 527))
        elif flags == 0x0F:
            output_restore_pair(files[3], static, offset)
        elif flags != 0x4F:
            raise ValueError("Unknown saved parameter storage layout.")
        if (
            entry[2:8] != selector
            and int.from_bytes(entry[2:6], "big") & 0x3FFFFF == int(oid[1])
            and entry[6:8] == selector[-2:]
            and int.from_bytes(entry[10:12], "big") == MODULE_CLASS
        ):
            raise ValueError("Ambiguous native occupancy parameter selector.")
        if entry[2:8] == selector:
            if selected is not None or size != 16 or entry[8] not in (0x6F, 0xEF) or entry[9] != 9:
                raise ValueError("Unrecognized or duplicate occupancy default storage.")
            if int.from_bytes(entry[10:12], "big") != MODULE_CLASS:
                raise ValueError("Stored occupancy default belongs to a different native class.")
            position = int.from_bytes(entry[12:14], "big")
            data = dynamic[position : position + 3]
            if len(data) != 3 or data[2] != (header_crc(data[:2]) ^ 255):
                raise ValueError("Invalid saved occupancy default checksum or offset.")
            code = int.from_bytes(data[:2], "big")
            if code not in range(len(STATES)):
                raise ValueError("Saved occupancy default is outside its state set.")
            selected = {"code": code, "offset": position, "directory_offset": offset}
    spans.sort()
    if any(next_start < end for (_, end), (next_start, _) in pairwise(spans)):
        raise ValueError("Saved parameter slots overlap.")
    return selected or {
        "code": binding["application_default"],
        "offset": None,
        "directory_offset": None,
    }


class OtherSavedChanges(ValueError):
    """A separate saved value changed alongside the requested occupancy edit."""


def verify_saved_change(before, after, binding, desired):
    if before[3] != after[3]:
        raise ValueError("Base application changed during the occupancy setting edit.")
    old, new = saved_setting(before, binding), saved_setting(after, binding)
    if new["code"] != desired or new["offset"] is None:
        raise ValueError("Requested occupancy default is absent from saved storage.")
    start = new["offset"]
    if old["offset"] is None:
        if (
            new["directory_offset"] != len(before[11])
            or after[11][:-16] != before[11]
            or start != len(before[12])
            or after[12][:-3] != before[12]
        ):
            raise OtherSavedChanges(
                "Additional saved configuration changed with the new occupancy entry."
            )
    elif (
        old["offset"] != start
        or before[11] != after[11]
        or before[12][:start] != after[12][:start]
        or before[12][start + 3 :] != after[12][start + 3 :]
    ):
        raise OtherSavedChanges("Unrelated existing saved configuration changed.")
    return {
        "previous": STATES[old["code"]],
        "saved": STATES[new["code"]],
        "base_application_identical": True,
        "other_saved_bytes_identical": True,
    }


class _ModuleProperties:
    @staticmethod
    def get_property_type(prop):
        return {
            75: ObjectIdentifier,
            77: CharacterString,
            BYPASS_TIMER: Boolean,
            **{p: Enumerated for p, _ in INPUTS.values()},
        }.get(int(prop))


def effective_mode(states):
    override, schedule, sensor = (states[k] for k in ("override", "schedule", "sensor"))
    if override in ("Occupied", "Unoccupied", "Standby"):
        return override
    if states["bypass_timer"]:
        return "Occupied" if schedule == "Occupied" else "Bypass"
    if schedule == "Occupied" and sensor == "Unoccupied":
        return "Standby"
    if schedule != "Not Set":
        return schedule
    return states["default"] if sensor == "Not Set" else sensor


async def read_property_group(session, groups, exchange):
    """Read the exact object/property selections on the pinned route in one ordinary request."""
    specifications = [
        ReadAccessSpecification(
            objectIdentifier=ObjectIdentifier(obj),
            listOfPropertyReferences=[PropertyReference(propertyIdentifier=p) for p in props],
        )
        for obj, _, props in groups
    ]
    for attempt in range(2):
        request = ReadPropertyMultipleRequest(listOfReadAccessSpecs=specifications)
        try:
            reply = await exchange(session, request, ReadPropertyMultipleACK)
            break
        except (TimeoutError, ValueError) as exc:
            reason = str(exc) or "timeout"
            missing = (
                isinstance(exc, TimeoutError)
                or reason == "Application File operation rejected: no-response"
            )
            if missing and attempt == 0:
                session.setdefault("occupancy_group_retries", []).append(reason)
                await asyncio.sleep(0.5)
                continue
            if not missing and reason not in {
                "Application File operation rejected: unrecognized-service",
                "Application File operation rejected: segmentation-not-supported",
            }:
                raise
            session.setdefault("occupancy_read_fallbacks", []).append(reason)
            return None

    rows = reply.listOfReadAccessResults
    if len(rows) != len(groups):
        raise ValueError("The grouped occupancy read contains a different object count.")
    values = {}
    for (obj, schema, props), row in zip(groups, rows, strict=True):
        if str(row.objectIdentifier) != obj or len(row.listOfResults) != len(props):
            raise ValueError(
                "The grouped occupancy read contains a different object or property count."
            )
        for prop, result in zip(props, row.listOfResults, strict=True):
            if int(result.propertyIdentifier) != prop or result.propertyArrayIndex is not None:
                raise ValueError(
                    "The grouped occupancy read returned a different property or index."
                )
            access = result.readResult
            if access.propertyAccessError is not None or access.propertyValue is None:
                raise ValueError(
                    f"The controller declined the grouped read of {obj} property {prop}."
                )
            try:
                values[obj, prop] = access.propertyValue.cast_out(schema.get_property_type(prop))
            except (ValueError, TypeError, AttributeError, RejectException) as exc:
                raise ValueError(
                    f"The grouped read of {obj} property {prop} has an unexpected datatype."
                ) from exc
    return values


async def grouped_values(session, binding, exchange):
    groups = (
        (binding["device"], DeviceObject, (75, 120, 77, 70, 44)),
        (
            binding["module"],
            _ModuleProperties,
            (75, 77, *(p for p, _ in INPUTS.values()), BYPASS_TIMER),
        ),
        (binding["output"], MultiStateValueObject, (75, 77, 81, 103, 110, 85)),
    )
    values = {}
    for group in groups:
        part = await read_property_group(session, [group], exchange)
        if part is None:
            return None
        values.update(part)
    return values


async def observe(path, session, binding, firmware, *, exchange=None):
    """Verify the named native module, controller and separate effective output on the pinned route."""
    if "evidence_layer" not in session:
        router = (
            session["config"].get("router")
            if session["target"].addrType == Address.remoteStationAddr
            else None
        )
        PropertyEvidence.pin(session, router)
    reader = ApplicationWire(path).reader
    budget = ReadBudget(max_requests=24)
    remaining_read_retries = 3
    grouped = await grouped_values(session, binding, exchange) if exchange is not None else None

    async def read(obj, prop, schema):
        nonlocal remaining_read_retries
        if grouped is not None:
            return grouped[obj, prop]
        while True:
            value, evidence = await reader.read(
                session,
                budget,
                obj,
                prop,
                schema,
                timeout=path.timeout,
                request_gap=path.request_gap,
            )
            if evidence["status"] != "timeout" or not remaining_read_retries:
                break
            remaining_read_retries -= 1
            await asyncio.sleep(0.5)
        if evidence["status"] != "ok":
            raise ValueError(f"Could not verify {obj} property {prop}: {evidence['status']}.")
        return value

    dev, mod, out = binding["device"], binding["module"], binding["output"]
    if (
        str(await read(dev, 75, DeviceObject)) != dev
        or int(await read(dev, 120, DeviceObject)) != 5
        or str(await read(dev, 77, DeviceObject)) != binding["name"]
        or str(await read(dev, 70, DeviceObject)) != binding["model"]
        or str(await read(dev, 44, DeviceObject)) != firmware
    ):
        raise ValueError("Controller identity differs from the reviewed native program.")
    if (
        str(await read(mod, 75, _ModuleProperties)) != mod
        or str(await read(mod, 77, _ModuleProperties)) != binding["reference"]
    ):
        raise ValueError("Occupancy determination module identity changed.")
    states = {}
    for name, (prop, labels) in INPUTS.items():
        code = int(await read(mod, prop, _ModuleProperties))
        if code not in range(len(labels)):
            raise ValueError(f"Unknown {name} occupancy state.")
        states[name] = labels[code]
    states["bypass_timer"] = bool(await read(mod, BYPASS_TIMER, _ModuleProperties))
    if (
        str(await read(out, 75, MultiStateValueObject)) != out
        or str(await read(out, 77, MultiStateValueObject)) != "EFF-OCC"
        or bool(await read(out, 81, MultiStateValueObject))
        or int(await read(out, 103, MultiStateValueObject)) != 0
    ):
        raise ValueError("Effective occupancy output identity or quality changed.")
    labels = [str(v) for v in await read(out, 110, MultiStateValueObject)]
    code = int(await read(out, 85, MultiStateValueObject))
    if (
        not 1 <= code <= len(labels)
        or labels[code - 1].casefold() != states["effective"].casefold()
        or states["effective"] != effective_mode(states)
    ):
        raise ValueError("Effective mode and independent output do not agree.")
    return states


async def write_reviewed(
    path, session, binding, firmware, reviewed, desired, *, before_send, read_exchange=None
):
    """One reviewed, journalled configuration write. The caller verifies saved files independently."""
    if desired not in STATES[:2] or not callable(before_send):
        raise ValueError("Select a named occupancy default and provide a durable dispatch journal.")
    fresh = await observe(path, session, binding, firmware, exchange=read_exchange)
    if fresh != reviewed or fresh["default"] == desired:
        raise ValueError("Occupancy review is stale or the selected setting already applies.")
    request = WritePropertyRequest(
        objectIdentifier=binding["module"],
        propertyIdentifier=DEFAULT,
        propertyValue=Enumerated(STATES.index(desired)),
        destination=session["target"],
    )
    wire = ApplicationWire(path)
    async with asyncio.timeout(12), wire.receive(session, request) as proof:
        try:
            reply = await confirmed_exchange(
                session["app"],
                request,
                single_attempt=True,
                response_timeout=5,
                before_send=before_send,
            )
        except ErrorRejectAbortNack as exc:
            reply = exc
    wire.validate(reply, session, request, proof)
    if isinstance(reply, ErrorRejectAbortNack):
        return {
            "acknowledged": False,
            "rejected": True,
            "reason": str(reply),
            "wire": proof["response"],
        }
    if not isinstance(reply, SimpleAckPDU) or reply.apduService != request.apduService:
        raise ValueError("Unexpected occupancy property acknowledgement.")
    return {"acknowledged": True, "rejected": False, "wire": proof["response"]}
