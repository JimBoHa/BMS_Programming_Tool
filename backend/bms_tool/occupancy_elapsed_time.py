"""Read-only evidence for a saved Binary Input elapsed-active-time counter during occupancy edits."""

import asyncio
from datetime import datetime

from bacpypes3.object import BinaryInputObject
from bacpypes3.primitivedata import Boolean, ObjectIdentifier, Unsigned

from . import native_occupancy_default as native
from .application_store import utc
from .moi_identity import MoiIdentity
from .mstp import header_crc


def selected_counter(files):
    candidates = []
    for _, row in native.directory_rows(files[11]):
        oid = int.from_bytes(row[2:6], "big")
        if oid >> 22 == 3 and int.from_bytes(row[6:8], "big") == 33:
            candidates.append(row)
    if len(candidates) != 1:
        return None
    row = candidates[0]
    if (
        len(row) != 16
        or row[8] not in (0x6F, 0xEF)
        or row[9] != 2
        or int.from_bytes(row[10:12], "big") != 242
    ):
        return None
    instance = int.from_bytes(row[2:6], "big") & 0x3FFFFF
    oid = str(ObjectIdentifier((3, instance)))
    image = MoiIdentity(files[3])
    owners = [record for record in image.records if image.reader.scalar(record, 75) == oid]
    if len(owners) != 1 or owners[0]["class_id"] != 242:
        return None
    owner = owners[0]
    offset = owner["offset"] + 6
    if int.from_bytes(image.data[offset : offset + 4], "big") != (242 << 22 | instance):
        return None
    name = image.reader.scalar(owner, 2390)
    start = int.from_bytes(row[12:14], "big")
    raw = files[12][start : start + 5]
    if (
        not isinstance(name, str)
        or not name
        or len(raw) != 5
        or raw[4] != (header_crc(raw[:4]) ^ 255)
    ):
        return None
    return {"object": oid, "name": name, "offset": start, "value": int.from_bytes(raw[:4], "big")}


async def observe(service, session, counter):
    oid = counter["object"]
    fields = (75, 77, 81, 103, 111, 33)
    started = utc()
    values = await native.read_property_group(
        session, [(oid, BinaryInputObject, fields)], service.files.ordinary_read_exchange
    )
    if values is None:
        values = {(oid, field): await service.path._read(session, oid, field) for field in fields}
    identity, name, offline, reliability, flags, elapsed = [values[oid, field] for field in fields]
    if (
        str(identity) != oid
        or str(name) != counter["name"]
        or not isinstance(offline, (bool, Boolean))
        or bool(offline)
        or not isinstance(reliability, int)
        or int(reliability) != 0
        or not isinstance(flags, (tuple, list))
        or len(flags) != 4
        or any(flags)
        or not isinstance(elapsed, Unsigned)
        or not 0 <= int(elapsed) <= 0xFFFFFFFF
    ):
        raise ValueError("The elapsed-time input identity, quality or counter differs.")
    return {
        "object": oid,
        "name": str(name),
        "started": started,
        "finished": utc(),
        "seconds": int(elapsed),
    }


async def baseline(service, session, before):
    counter = selected_counter(before)
    if counter is None:
        return None
    try:
        sample = await observe(service, session, counter)
        if sample["seconds"] < counter["value"]:
            raise ValueError("The live elapsed-time counter is below its saved value.")
        return {"status": "observed", "sample": sample}
    except (ValueError, OSError, TimeoutError) as exc:
        return {"status": "unavailable", "reason": str(exc)[:240] or type(exc).__name__}


async def verify(service, session, before, after, binding, desired, review):
    old, new = selected_counter(before), selected_counter(after)
    first = review["sample"]
    if (
        old is None
        or new is None
        or any(old[k] != new[k] for k in ("object", "name", "offset"))
        or first["object"] != old["object"]
        or first["name"] != old["name"]
        or not old["value"] <= first["seconds"] <= new["value"]
        or old["value"] == new["value"]
    ):
        raise ValueError("The saved difference is not an advancing reviewed elapsed-time counter.")
    offset = new["offset"]
    copy = bytearray(after[12])
    copy[offset : offset + 5] = before[12][offset : offset + 5]
    proof = native.verify_saved_change(before, {**after, 12: bytes(copy)}, binding, desired)
    samples = []
    previous = first
    for index in range(2):
        if index:
            await asyncio.sleep(1)
        sample = await observe(service, session, new)
        started, finished = (datetime.fromisoformat(sample[k]) for k in ("started", "finished"))
        prior_start, prior_end = (
            datetime.fromisoformat(previous[k]) for k in ("started", "finished")
        )
        interval = (finished - prior_start).total_seconds()
        if (
            not prior_start <= prior_end <= started <= finished
            or sample["seconds"] < new["value"]
            or not 0 <= sample["seconds"] - previous["seconds"] <= interval + 2
        ):
            raise ValueError(
                "Live elapsed-time counter readings disagree with saved value or elapsed wall time."
            )
        samples.append(sample)
        previous = sample
    return {
        **proof,
        "other_saved_bytes_identical": False,
        "other_configuration_preserved": True,
        "elapsed_active_time": {
            "object": new["object"],
            "name": new["name"],
            "property": 33,
            "original_seconds": old["value"],
            "saved_seconds": new["value"],
            "before": first,
            "after": samples,
        },
    }
