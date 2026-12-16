"""Prepare a separate local application copy with measured fan history, never a receipt."""

from bacpypes3.primitivedata import ObjectIdentifier

from . import native_parallel_totals as totals
from .moi_identity import MoiIdentity, seal, sha
from .native_inputs import archive
from .native_snapshot_restore import Hash, merged, records, value_bytes


class CopyRequest(totals.FanTotalsReview):
    copy_binding_sha256: Hash


def unsigned(value):
    if type(value) is not int or not 0 <= value < 2**32:
        raise ValueError("Fan history requires a measured Unsigned32 value.")
    size = max(1, (value.bit_length() + 7) // 8)
    return bytes([0x20 + size]) + value.to_bytes(size, "big") + b"\x2f"


def edits(app, points):
    result = {}
    objects = records(app)
    expected = totals.classes(totals.OCCUPANCY in points)
    if set(points) != set(expected):
        raise ValueError("Unexpected measured counter group.")
    timer_only = totals.idle_timer_only(points)
    unchanged_occupancy = totals.fan_cycles_only(points)
    for name, cid in expected.items():
        row = points[name]
        instance = int(ObjectIdentifier(row["object"])[1])
        key = (cid << 22) | instance
        record = objects.get(key)
        if not record or app.reader.scalar(record, 75) != row["object"]:
            raise ValueError("Fan reference differs from the selected native drawing.")
        if name == totals.OCCUPANCY and (
            app.reader.scalar(record, 2390) != "ZN-TOCC"
            or not row["object"].startswith("binary-value,")
            or (row["live"]["changes"] - row["saved"]["changes"]) % 2
        ):
            raise ValueError("Expected a completed temporary occupancy cycle.")
        for field, pid in totals.FIELDS.items():
            before, after = row["saved"][field], row["live"][field]
            original, replacement = unsigned(before), unsigned(after)
            if (
                after < before
                or (
                    after == before
                    and not timer_only
                    and not (unchanged_occupancy and name == totals.OCCUPANCY)
                )
                or app.reader.scalar(record, pid) != before
                or value_bytes(app, record, pid) != original
            ):
                raise ValueError("The saved fan total or its native encoding differs.")
            result[key, pid] = (original, replacement)
    return result


def rebuild(app, replacements):
    by_id = records(app)
    if len(by_id) != len(app.records) or len(replacements) not in (4, 6):
        raise ValueError("Ambiguous native objects or fan counters.")
    if len(replacements) == 6:
        for cid in (239, 242, 168):
            items = [(key, pid) for key, pid in replacements if key >> 22 == cid]
            if len({k for k, _ in items}) != 1 or {pid for _, pid in items} != {15, 33}:
                raise ValueError("Expected relay, current proof and temporary occupancy totals.")
    spans = {}
    for (key, prop), (old, new) in replacements.items():
        item = by_id[key]["properties"][prop]
        start, end = item["value_start_offset"], item["value_end_offset"]
        if app.data[start:end] != old:
            raise ValueError("Unexpected fan counter bytes in local copy.")
        spans.setdefault(key, []).append((start, end, new))
    parts = []
    for key, record in by_id.items():
        start, end = record["offset"], record["end_offset"]
        raw = bytearray()
        for i, j, new in sorted(spans.get(key, [])):
            if not start <= i < j <= end:
                raise ValueError("Overlapping fan counter locations.")
            raw.extend(app.data[start:i])
            raw.extend(new)
            start = j
        raw.extend(app.data[start:end])
        parts.append(bytes(raw))
    return archive(app, parts)


def carry(image, points):
    """Change the confirmed totals only. Reverse and compare the entire expanded image."""
    original = MoiIdentity(image)
    if original.reader.errors or original.summary()["format_versions"] != {"acs": 62, "dmcs": 62}:
        raise ValueError("Select a readable release 62 application.")
    changes = edits(original, points)
    output = rebuild(original, changes)
    updated = MoiIdentity(output)
    if updated.reader.errors or list(records(original)) != list(records(updated)):
        raise ValueError("Fan history changed native object order or readability.")
    for (key, pid), (_, value) in changes.items():
        if updated.reader.scalar(records(updated)[key], pid) != int.from_bytes(value[1:-1], "big"):
            raise ValueError("Reopened fan history does not match the observed totals.")
    reverse = {key: (new, old) for key, (old, new) in changes.items()}
    if MoiIdentity(rebuild(updated, reverse)).data != original.data:
        raise ValueError("An unrelated native byte changed in the fan history copy.")
    return output


async def export(native, options):
    """Read the two fan points again. Never accept measurements or a file from the caller."""
    report = await totals.review(native, options)
    if (
        report["status"] != "live_ahead"
        or report.get("copy_binding_sha256") != options.copy_binding_sha256
        or report["evidence_sha256"]
        != seal({k: v for k, v in report.items() if k != "evidence_sha256"})
    ):
        raise ValueError("The selected fan cycle changed. Review the live totals again.")
    capture, files = native.check_capture(options)
    if (
        capture["evidence_sha256"] != options.snapshot_sha256
        or capture["identity"] != report["identity"]
        or capture["target"] != report["target"]
    ):
        raise ValueError("The selected fan backup changed during export.")
    image, original, *_ = merged(files)
    if sha(original.data) != report["effective_sha256"]:
        raise ValueError("The application changed during export.")
    return carry(image, report["points"])
