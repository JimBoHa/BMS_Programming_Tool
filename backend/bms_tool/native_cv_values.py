"""Encode release-declared CV application values from CAF XML."""

import math
import re
import struct

from bacpypes3.primitivedata import (
    Boolean,
    Double,
    Enumerated,
    Integer,
    ObjectIdentifier,
    Real,
    Unsigned,
)

from .caf import Q
from .native_caf_values import COMPOSITES, INTEGERS, NUMERIC
from .native_inputs import encoded


def uint(text, limit):
    if not re.fullmatch(r"[0-9]{1,10}", text or "") or int(text) > limit:
        raise ValueError("Missing or out-of-range unsigned number.")
    return int(text)


def _bytes(kind, data):
    length = len(data)
    if length < 5:
        return bytes([kind << 4 | length]) + data
    size = (
        bytes([length])
        if length < 254
        else b"\xfe" + struct.pack(">H", length)
        if length <= 65535
        else b"\xff" + struct.pack(">I", length)
    )
    return bytes([kind << 4 | 5]) + size + data


def _boundary(depth, end=False):
    if depth >= 15:
        raise ValueError("Unsupported native nesting depth.")
    return bytes([depth << 4 | (15 if end else 14)])


def check_node(node, attributes=(), *, group=False):
    if (
        set(node.attrib) - set(attributes)
        or (node.tail or "").strip()
        or ((node.text or "").strip() if group else len(node))
    ):
        raise ValueError("Unexpected CAF attributes, fields or mixed content.")


def _calendar(kind, text):
    parts = text.split(".")
    if len(parts) != 4:
        raise ValueError("Expected four date or time fields.")
    bounds = (
        ((1900, 2154), (1, 14), (1, 34), (1, 7))
        if kind == "date"
        else ((0, 23), (0, 59), (0, 59), (0, 99))
    )
    raw = bytearray()
    for i, (value, (minimum, maximum)) in enumerate(zip(parts, bounds, strict=True)):
        if value == "*":
            raw.append(255)
            continue
        number = uint(value, maximum)
        if number < minimum:
            raise ValueError("Invalid date or time field.")
        raw.append(number - (1900 if kind == "date" and i == 0 else 0))
    return _bytes(10 if kind == "date" else 11, raw)


def _atomic(node, kind, definition, depth):
    check_node(
        node,
        {"enum": ("set",), "bits": ("set",), "BACoid": ("id",), "attrref": ("id",)}.get(kind, ()),
    )
    value = node.text or ""
    if kind in ("string", "attrref", "objref"):
        raw = _bytes(7, b"\x04" + value.encode("utf-16-be"))
        if kind != "string":
            raw += _boundary(depth + 1) + _boundary(depth + 1, True)
        if kind == "attrref":
            raw += encoded(Enumerated(uint(node.get("id"), 4294967295)))
        return raw
    if kind in INTEGERS:
        low, high = INTEGERS[kind]
        if not re.fullmatch(r"-?[0-9]{1,10}", value) or not low <= int(value) <= high:
            raise ValueError("Integer outside the release declaration.")
        return encoded((Unsigned if low == 0 else Integer)(int(value)))
    if kind == "enum":
        declared = definition.enum_set
        if declared and node.get("set") not in (None, declared):
            raise ValueError("Enum set disagrees with the release declaration.")
        if node.get("set"):
            uint(node.get("set"), 4294967295)
        return encoded(Enumerated(uint(value, 4294967295)))
    if kind == "boolean" and value in ("0", "1", "true", "false"):
        return encoded(Boolean(value in ("1", "true")))
    if kind == "BACoid":
        return encoded(ObjectIdentifier((uint(node.get("id"), 1023), uint(value, 4194303))))
    if kind in ("float", "double"):
        if not re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", value, re.ASCII):
            raise ValueError("Expected a decimal number.")
        val = float(value)
        if not math.isfinite(val) or (kind == "float" and abs(val) > 3.4028235677973362e38):
            raise ValueError("Number exceeds its native precision.")
        return encoded((Real if kind == "float" else Double)(val))
    if kind == "hexBinary" and re.fullmatch(r"(?:[0-9a-fA-F]{2})*", value):
        return _bytes(6, bytes.fromhex(value))
    if kind == "bits" and re.fullmatch("[01]*", value):
        if node.get("set") is not None:
            if not definition.enum_set or node.get("set") != definition.enum_set:
                raise ValueError("Bit string set disagrees with the release declaration.")
            uint(node.get("set"), 4294967295)
        if definition.bit_width is not None and len(value) != definition.bit_width:
            raise ValueError("Bit string width differs from the release declaration.")
        unused = (-len(value)) % 8
        bits = value + "0" * unused
        return _bytes(
            8, bytes([unused]) + bytes(int(bits[i : i + 8], 2) for i in range(0, len(bits), 8))
        )
    if kind in ("date", "time"):
        return _calendar(kind, value)
    raise ValueError(f"Unsupported native {kind} value.")


def encode_value(node, definition, depth=2):
    kind = definition.kind
    if kind == "numeric" and node.tag.removeprefix(Q) in NUMERIC.values():
        kind = node.tag.removeprefix(Q)
    if node.tag != Q + kind:
        raise ValueError(f"Expected a {kind} according to the release declaration.")
    group = kind in COMPOSITES and depth > 2
    if kind in ("array", "listof"):
        check_node(node, group=True)
        raw = b"".join(encode_value(i, definition.fields[0], depth + 1) for i in node)
    elif kind == "struct":
        check_node(node, group=True)
        if len(node) != len(definition.fields):
            raise ValueError("Unexpected structure field count.")
        children = []
        for wrapper, field in zip(node, definition.fields, strict=True):
            check_node(wrapper, group=True)
            if wrapper.tag != Q + "structElement" or len(wrapper) != 1:
                raise ValueError("Expected a single structure element.")
            children.append(encode_value(wrapper[0], field, depth + 1))
        raw = b"".join(children)
    else:
        raw = _atomic(node, kind, definition, depth)
    return _boundary(depth) + raw + _boundary(depth, True) if group else raw
