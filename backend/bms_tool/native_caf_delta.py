"""Compare an exported CAF and an edited copy at native scalar precision."""

import math
import struct

from .caf import Q
from .moi_signal_defaults import encoded_value


def value_shape(node):
    text = node.text or ""
    if len(node):
        text = text.strip()
    elif node.tag == Q + "float":
        text = encoded_value(text)[0]
    elif node.tag == Q + "double":
        try:
            value = float(text)
        except (OverflowError, ValueError) as exc:
            raise ValueError("Invalid CAF double.") from exc
        if not math.isfinite(value):
            raise ValueError("Nonfinite CAF double.")
        text = struct.pack(">d", value)
    elif node.tag == Q + "boolean":
        if text.strip() not in {"0", "1", "true", "false"}:
            raise ValueError("Invalid CAF Boolean.")
        text = text.strip() in {"true", "1"}
    return (
        node.tag,
        tuple(sorted(node.attrib.items())),
        text,
        tuple((value_shape(c), (c.tail or "").strip()) for c in node),
    )


def difference(before, after):
    for archive in (before, after):
        root = archive.root
        if (
            root.tag != Q + "objects"
            or root.attrib
            or (root.text or "").strip()
            or archive.extra_entries
        ):
            raise ValueError("Unknown document structure in the engineering CAF.")
    if before.objects.keys() != after.objects.keys():
        raise ValueError("CAF object membership differs from the native application.")
    changes = []
    for ref, old in before.objects.items():
        new = after.objects[ref]
        if old.attrib != new.attrib or any((v or "").strip() for v in (new.text, new.tail)):
            raise ValueError("CAF object identity or metadata changed.")
        fields = []
        for obj in (old, new):
            if any(n.tag != Q + "property" or (n.tail or "").strip() for n in obj):
                raise ValueError("Extra engineering or simulation records cannot be compiled.")
            fields.append({n.get("id"): n for n in obj})
        if fields[0].keys() != fields[1].keys():
            raise ValueError("CAF property membership differs from the native application.")
        for pid, prop in fields[0].items():
            updated = fields[1][pid]
            if value_shape(prop) != value_shape(updated):
                if len(changes) >= 1024:
                    raise ValueError("One native copy supports at most 1024 changed properties.")
                changes.append((ref, int(pid), prop, updated))
    return changes
