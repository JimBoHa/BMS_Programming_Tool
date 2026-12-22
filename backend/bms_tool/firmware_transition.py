"""Audit the actual applications on either side of an independently performed upgrade."""

import re
from datetime import datetime

from .moi_identity import sha
from .native_backup_import import MAX_ARCHIVE
from .native_firmware_review import _read, _review
from .native_snapshot_restore import records, value_bytes


def build_number(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){3}", value
    ):
        raise ValueError("Use a four-part firmware build number.")
    parts = tuple(map(int, value.split(".")))
    if not parts[0] or max(parts) > 65535:
        raise ValueError("Firmware build component outside the supported range.")
    return parts


def same_controller(first, second):
    # Only release attributes may differ. Never use this relaxation for restoration.
    def stable(doc):
        return {
            k: v
            for k, v in doc["identity"].items()
            if k not in ("firmware-revision", "application-software-version")
        }

    if first["target"] != second["target"] or stable(first) != stable(second):
        raise ValueError("Upgrade evidence must have the same route and controller identity.")
    start, end = (datetime.fromisoformat(x["captured_at"]) for x in (first, second))
    if (
        start.utcoffset() is None
        or end.utcoffset() is None
        or end <= start
        or first["request"]["restore_capture_id"] == second["request"]["restore_capture_id"]
    ):
        raise ValueError("Supply independent captures in increasing time order.")


def _settings(parameters):
    return {(p["class"] << 22 | p["instance"], p["property"]) for p in parameters.parameters}


def _ref(key, prop=None):
    result = {"class": key >> 22, "instance": key & 0x3FFFFF}
    if prop is not None:
        result["property"] = prop
    return result


def compare_effective(before, after):
    """Compare opaque property bytes as well as saved slot locations, independent of ordering."""
    old, new = before[0], after[0]
    left, right = records(old), records(new)
    previous, current = _settings(before[1]), _settings(after[1])
    saved = previous | current

    def value(app, index, k, pid):
        if k in index and pid in index[k]["properties"]:
            return value_bytes(app, index[k], pid)
        return None

    changes = []
    other = 0
    for key in sorted(left.keys() & right.keys()):
        a, b = left[key], right[key]
        if old.data[a["offset"] : a["end_offset"]] == new.data[b["offset"] : b["end_offset"]]:
            continue
        found = False
        for pid in sorted(a["properties"].keys() | b["properties"].keys()):
            u, v = value(old, left, key, pid), value(new, right, key, pid)
            if u == v:
                continue
            found = True
            changes.append(
                {
                    **_ref(key, pid),
                    "change": "added" if u is None else "removed" if v is None else "changed",
                    "saved": (key, pid) in saved,
                }
            )
        if not found:
            other += 1
    locations = []
    different = []
    for k, pid in sorted(saved):
        u, v = value(old, left, k, pid), value(new, right, k, pid)
        if u is None or v is None or u != v:
            different.append(_ref(k, pid))
        if (k, pid) in previous ^ current:
            locations.append(
                {
                    **_ref(k, pid),
                    "now_saved": (k, pid) in current,
                    "value_bytes_match": u is not None and u == v,
                }
            )
    return {
        "added_objects": [_ref(k) for k in sorted(right.keys() - left.keys())],
        "removed_objects": [_ref(k) for k in sorted(left.keys() - right.keys())],
        "object_order_identical": list(left) == list(right),
        "records_changed_without_property_delta": other,
        "properties": changes,
        "saved_fields_compared": len(saved),
        "saved_fields_missing_or_changed": different,
        "saved_slot_changes": locations,
        "effective_image_match": sha(old.data) == sha(new.data),
    }


def review_transition(before, after, expected):
    destination = build_number(expected)
    try:
        old, first, _, left = _review(_read(before, MAX_ARCHIVE))
        new, second, _, right = _review(_read(after, MAX_ARCHIVE))
        same_controller(first, second)
        if (
            build_number(new["firmware"]) != destination
            or build_number(old["firmware"]) >= destination
        ):
            raise ValueError("Expected an upgrade to the specified firmware build.")
        if old["model"] != new["model"]:
            raise ValueError("Application model changed across firmware builds.")
        delta = compare_effective(left, right)
        return {
            "profile": "native-firmware-transition/1",
            "before": old,
            "after": new,
            "comparison": delta,
            "review_required": not delta["effective_image_match"]
            or bool(delta["saved_slot_changes"]),
            "boot_code_verified": False,
            "published_points_verified": False,
            "restart_verified": False,
            "controller_queries": False,
            "field_transfer_enabled": False,
        }
    except (KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise ValueError("Incomplete native upgrade evidence.") from exc
