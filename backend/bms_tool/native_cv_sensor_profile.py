"""Offline retention of a single mapped SA sensor's native registration."""

from collections import Counter

from bacpypes3.pdu import PDUData
from bacpypes3.primitivedata import TagClass, TagList

from .moi_identity import sha
from .native_inputs import archive, raw_property, record_instance, replace_properties

# Keep the entire registration together, including its structured reference.
_PROFILE = (9, 2, 9, 7, 9, 7, 7, 9, 9, 2, (2, 3), 12, 9, 2, 12, (3, 3), 7, 2, 7)


def _tags(raw):
    if not raw or raw[-1:] != b"\x2f":
        raise ValueError("Missing or truncated SA declaration.")
    try:
        return [
            (int(t.tag_class), t.tag_number, bytes(t.tag_data))
            for t in TagList.decode(PDUData(raw[:-1]))
        ]
    except Exception as exc:
        raise ValueError("Cannot decode SA declaration.") from exc


def _declarations(raw):
    """Match the complete remote binding and metadata, allowing new local IDs."""
    tags = _tags(raw)
    bindings = Counter()
    pos = 0
    while pos < len(tags):
        if (
            tags[pos][:2] != (2, 3)
            or pos + 4 >= len(tags)
            or tags[pos + 1][:2] != (0, 12)
            or len(tags[pos + 1][2]) != 4
            or tags[pos + 2][:2] != (2, 4)
            or tags[pos + 3][:2] != (0, 12)
            or len(tags[pos + 3][2]) != 4
        ):
            raise ValueError("Unrecognized SA channel binding.")
        # local_io_host already validates nested tag framing and local ownership.
        start = pos + 2
        kind = int.from_bytes(tags[pos + 1][2], "big") >> 22
        pos = start
        while pos < len(tags) and tags[pos][:2] != (3, 3):
            if tags[pos][:2] == (2, 3):
                raise ValueError("Nested SA declaration is ambiguous.")
            pos += 1
        if pos == len(tags):
            raise ValueError("Truncated SA channel binding.")
        bindings[kind, tuple(tags[start:pos])] += 1
        pos += 1
    if not bindings:
        raise ValueError("Empty SA mapping.")
    return bindings


def _sensor(app):
    devices = [r for r in app.records if r["class_id"] in (627, 910)]
    if len(devices) != 1 or devices[0]["class_id"] != 910:
        raise ValueError("Retention requires exactly one class 910 network sensor.")
    device = devices[0]
    read = app.reader.scalar
    instance = record_instance(app, device)
    ref = read(device, 32527)
    if not isinstance(ref, str):
        raise ValueError("Missing SA reference.")
    parent, _, leaf = ref.rpartition(".")
    parents = [r for r in app.records if r["class_id"] == 307 and read(r, 32527) == parent]
    if (
        read(device, 75) != f"910,{instance}"
        or leaf != f"910_{instance}"
        or not parent
        or len(parents) != 1
        or read(parents[0], 75) != f"307,{record_instance(app, parents[0])}"
        or not parent.endswith(f"/307_{record_instance(app, parents[0])}")
    ):
        raise ValueError("SA sensor or bus identity is unclear.")
    address = read(device, 2858)
    if type(address) is not int or not 1 <= address <= 254:
        raise ValueError("Expected an assigned SA sensor address.")
    profile = raw_property(app, device, 4872)
    if not profile or len(profile) > 1024:
        raise ValueError("Missing or oversized SA profile.")
    tags = _tags(profile)
    shape = tuple(n if c == TagClass.application else (c, n) for c, n, _ in tags)
    if shape != _PROFILE or any(
        (n == 12 and len(data) != 4)
        or (n in (2, 9) and not 1 <= len(data) <= 4)
        or (n == 7 and not data)
        for c, n, data in tags
        if c == TagClass.application
    ):
        raise ValueError("Unsupported SA sensor profile layout.")
    return device, (parent, address), profile, _declarations(raw_property(app, device, 1248))


def retain(current, draft):
    """Use only after both applications pass the existing target and host checks."""
    src, source, original, available = _sensor(current)
    dst, target, proposed, requested = _sensor(draft)
    if source != target or not requested <= available:
        raise ValueError("SA bus, address or remote channel definition differs from the backup.")
    info = {
        "address": source[1],
        "source": current.reader.scalar(src, 75),
        "destination": draft.reader.scalar(dst, 75),
        "property": 4872,
        "original_sha256": sha(original),
        "proposed_sha256": sha(proposed),
        "retained_channels": requested.total(),
        "omitted_channels": available.total() - requested.total(),
        "changed": original != proposed,
    }
    if not info["changed"]:
        return draft.source, info
    output = archive(
        draft,
        [
            replace_properties(draft, r, {4872: original[:-1]})
            if r is dst
            else draft.data[r["offset"] : r["end_offset"]]
            for r in draft.records
        ],
    )
    return output, info
