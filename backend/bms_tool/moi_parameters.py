"""Merge captured parameter storage into a native application without vendor code.

PSS selectors use native class metadata, not a controller-model inventory. Values
are read from bounds-checked slots with their per-value CRC. The compiler changes
only application properties represented by the captured parameter directory;
unknown application datatypes prevent a transfer. Non-application slots remain
in the retained original backup and are never invented in the program.
"""

import struct
import zlib

from bacpypes3.pdu import PDUData
from bacpypes3.primitivedata import (
    Boolean,
    CharacterString,
    ClosingTag,
    Enumerated,
    Integer,
    ObjectIdentifier,
    OpeningTag,
    Real,
    Tag,
    TagClass,
    TagList,
    Unsigned,
)

from .box_flow_results import flow_samples, result_bits
from .moi_application import _atomic
from .moi_identity import MoiIdentity, sha
from .mstp import header_crc
from .native_command_restore import command_restore_mask
from .saved_output_restore import output_restore_pair

# Native storage types, independent of product code and expansion count.
STORAGE = {
    1: (1, Boolean),
    2: (4, Unsigned),
    4: (4, Real),
    9: (2, Enumerated),
    12: (4, ObjectIdentifier),
    16: (1, Unsigned),
    17: (2, Integer),
    18: (2, Unsigned),
}


def _encode(tags):
    return bytes(TagList(tags).encode().pduData)


def _inline_tags(data):
    if not data or data[0] != 0x1E:
        raise ValueError("Unsupported inline application parameter datatype.")
    pdu, tags, depth = PDUData(data), [], []
    while pdu.pduData:
        tag = Tag.decode(pdu)
        tags.append(tag)
        if tag.tag_class == TagClass.opening:
            depth.append(tag.tag_number)
        elif tag.tag_class == TagClass.closing:
            if not depth or depth.pop() != tag.tag_number:
                raise ValueError("Mismatched inline parameter group.")
            if not depth:
                break
        if len(depth) > 16 or len(tags) > 4096:
            raise ValueError("Inline parameter exceeds its framing budget.")
    if depth or any(pdu.pduData):
        raise ValueError("Inline parameter has unsupported trailing data.")
    if not tags or tags[-1].tag_number != 1:
        raise ValueError("Unterminated inline parameter group.")
    return tags[1:-1]


def _inline(data, datatype):
    if datatype not in (7, 24):
        raise ValueError("Unsupported inline application parameter datatype.")
    return _encode([*_inline_tags(data), ClosingTag(2)])


def _superseded_description(app, record, row, following, *, supported_classes=(526,)):
    """Recognize an inactive description immediately preceding its active copy."""
    oid = int.from_bytes(row[2:6], "big")
    instance = oid & 4194303
    native_class = int.from_bytes(row[10:12], "big")
    size = int.from_bytes(following[:2], "big")
    if (
        (app.reader.scalar(app.root, 4128), app.reader.scalar(app.root, 4129)) != (62, 62)
        or int.from_bytes(row[6:8], "big") != 28
        or row[9] != 7
        or oid >> 22 != 2
        or record is None
        or native_class not in supported_classes
        or record["class_id"] != native_class
        or app.reader.scalar(record, 75) != f"analog-value,{instance}"
        or not 14 <= size <= len(following)
        or following[2:8] != row[2:8]
        or following[8] != 0x4F
        or following[9:12] != row[9:12]
    ):
        raise ValueError("Unqualified inactive inline description or missing active partner.")
    for entry in (row, following[:size]):
        tags = TagList.decode(PDUData(_inline(bytes(entry[12:-2]), 7)[:-1]))
        if len(tags) != 1:
            raise ValueError("A paired inline description requires exactly one character string.")
        _atomic(tags[0], CharacterString)
    return {
        "class": native_class,
        "instance": instance,
        "property": 28,
        "role": "superseded-inline-description",
        "directory_sha256": sha(row),
        "active_value_sha256": sha(_inline(bytes(following[12 : size - 2]), 7)),
        "policy": "Original backup retains this record. The following active description supplies the application value.",
    }


class ParameterApplication:
    def __init__(self, archive, static, dynamic, *, read_box_flow=False):
        self.application = app = MoiIdentity(archive)
        if not isinstance(static, bytes) or not 1 <= len(static) <= 128 * 1024:
            raise ValueError("Static parameter directory exceeds the capture profile.")
        if not isinstance(dynamic, bytes) or not 1 <= len(dynamic) <= 128 * 1024:
            raise ValueError("Dynamic parameter storage exceeds the capture profile.")
        objects = {}
        for record in app.records:
            oid = int.from_bytes(app.data[record["offset"] + 6 : record["offset"] + 10], "big")
            if oid in objects:
                raise ValueError("Duplicate native object identifiers prevent parameter matching.")
            objects[oid] = record
        self.replacements, self.insertions, self.parameters = {}, {}, []
        self.retained_runtime_parameters = []
        self.box_flow_results = []
        active_masks = {}
        used, selectors, resolved_selectors, offset = {}, {}, set(), 0
        while offset < len(static):
            length = int.from_bytes(static[offset : offset + 2], "big")
            if length < 14 or offset + length > len(static):
                raise ValueError("Static parameter directory has invalid record framing.")
            row = static[offset : offset + length]
            oid, pid = int.from_bytes(row[2:6], "big"), int.from_bytes(row[6:8], "big")
            flags, datatype, cid = row[8], row[9], int.from_bytes(row[10:12], "big")
            selector = (oid, pid)
            # Unsaved command/runtime slots can repeat the same selector while
            # owning distinct storage ranges. This is not permission to accept
            # duplicate saved values, mixed flags or different native classes.
            repeated_unsaved = flags == 0x27 and selectors.get(selector) == (0x27, cid)
            if cid > 1023 or (selector in selectors and not repeated_unsaved):
                raise ValueError("Static parameter selector is invalid or duplicated.")
            record = objects.get((cid << 22) | (oid & 4194303))
            if flags == 0x0F:
                if (cid, pid, datatype) == (251, 721, 8):
                    _, active = output_restore_pair(archive, static, offset)
                    # One native BitString, zero unused bits, followed by the property close.
                    value = bytes([0x83, 0]) + active + bytes([0x2F])
                    active_masks[offset + length] = value
                    receipt = {
                        "class": cid,
                        "instance": oid & 4194303,
                        "property": pid,
                        "role": "superseded-output-restore-mask",
                        "directory_sha256": sha(row),
                        "active_value_sha256": sha(value),
                    }
                else:
                    receipt = _superseded_description(
                        app,
                        record,
                        row,
                        memoryview(static)[offset + length :],
                        supported_classes=(526, 527),
                    )
                self.retained_runtime_parameters.append(receipt)
                offset += length
                continue
            selectors[selector] = (flags, cid)
            # A directory may retain the root's logical reference identity
            # (for example 8-1) while the native root header uses its assigned
            # BACnet Device instance. Resolve only the exact declared reference
            # and root class; never guess an alias from the model or instance 1.
            logical_root = (
                cid == app.root["class_id"] and oid >> 22 == 8 and app.ref == f"8-{oid & 4194303}"
            )
            if logical_root:
                if record is not None and record is not app.root:
                    raise ValueError("Saved root selector conflicts with another native object.")
                record = app.root
            if record is app.root and oid >> 22 != 8:
                raise ValueError("Saved Device selector has a non-Device external object type.")
            resolved_instance = (
                int.from_bytes(app.data[record["offset"] + 6 : record["offset"] + 10], "big")
                & 4194303
                if record is not None
                else oid & 4194303
            )
            prop = record["properties"].get(pid) if record else None
            value = None
            if flags in (0x6F, 0xEF, 0x67, 0x27):
                if length != 16 or datatype not in STORAGE:
                    raise ValueError("Unsupported dynamic parameter storage datatype.")
                width, kind = STORAGE[datatype]
                position = int.from_bytes(row[12:14], "big")
                end = position + width
                if end >= len(dynamic) or any(i in used for i in range(position, end + 1)):
                    raise ValueError("Dynamic parameter offsets overlap or exceed the capture.")
                payload = dynamic[position:end]
                used.update(dict.fromkeys(range(position, end + 1)))
                if flags in (0x67, 0x27):
                    if prop is not None:
                        raise ValueError("Application parameter has no valid saved value.")
                    # An explicitly unsaved, unreferenced slot has no value to
                    # decode. Firmware can leave its old payload/CRC behind.
                    # Its complete range remains reserved and bounds checked.
                    offset += length
                    continue
                if dynamic[end] != header_crc(payload) ^ 0xFF:
                    raise ValueError("Dynamic parameter checksum does not match its value.")
                if kind is Real:
                    value = b"\x44" + payload + b"\x2f"
                    # Preserve the exact IEEE bits, including signed zero; do not
                    # round trip the value through Python floating point.
                    if (int.from_bytes(payload, "big") & 0x7F800000) == 0x7F800000:
                        raise ValueError("Nonfinite saved application parameter.")
                elif kind is Boolean:
                    if payload not in (b"\x00", b"\x01"):
                        raise ValueError("Saved Boolean is outside its native encoding.")
                    value = _encode([*Boolean(bool(payload[0])).encode(), ClosingTag(2)])
                elif kind is ObjectIdentifier:
                    identifier = int.from_bytes(payload, "big")
                    value = _encode(
                        [
                            *ObjectIdentifier((identifier >> 22, identifier & 4194303)).encode(),
                            ClosingTag(2),
                        ]
                    )
                else:
                    number = int.from_bytes(payload, "big", signed=kind is Integer)
                    value = _encode([*kind(number).encode(), ClosingTag(2)])
            elif flags == 0x4F:
                if read_box_flow is True and cid == 612 and pid in (3668, 3669):
                    if (
                        oid >> 22 != cid
                        or record is None
                        or record["class_id"] != cid
                        or app.summary()["format_versions"] != {"acs": 60, "dmcs": 60}
                        or datatype != (8 if pid == 3668 else 22)
                        or prop is not None
                    ):
                        raise ValueError("Unqualified native box flow test result storage.")
                    tags = _inline_tags(row[12:-2])
                    values = result_bits(tags) if pid == 3668 else flow_samples(tags, 2)
                    self.box_flow_results.append(
                        {
                            "class": cid,
                            "instance": resolved_instance,
                            "property": pid,
                            "encoded_sha256": sha(_encode(tags)),
                            "value": values,
                        }
                    )
                    offset += length
                    continue
                if offset in active_masks:
                    value = active_masks.pop(offset)
                elif (cid, pid, datatype) == (526, 721, 8):
                    value = command_restore_mask(app, record, oid, row[12:-2])
                else:
                    value = _inline(row[12:-2], datatype)
            else:
                raise ValueError("Unsupported saved parameter storage flags.")
            # Binary Change_Of_State_Time is a read-only runtime timestamp.
            # Its PSS slot is an Unsigned epoch value, whereas the application
            # attribute is a date/time structure. Storage type is not an
            # application schema. Never synthesize an Unsigned application
            # property from that slot or reset the controller's event time.
            if record is not None and pid == 16 and oid >> 22 in (3, 4, 5):
                if datatype != 2:
                    raise ValueError("Unsupported saved binary timestamp storage type.")
                if prop is not None:
                    raise ValueError(
                        "Existing binary timestamp application encoding is unqualified."
                    )
                self.retained_runtime_parameters.append(
                    {
                        "class": cid,
                        "instance": resolved_instance,
                        "property": pid,
                        "role": "binary-change-of-state-time",
                        "stored_epoch_seconds": int.from_bytes(payload, "big"),
                        "policy": "Retained in the original PSS backup; not an application default or writable runtime timestamp.",
                    }
                )
                offset += length
                continue
            resolved = (cid, resolved_instance, pid)
            if record is not None:
                if resolved in resolved_selectors:
                    raise ValueError(
                        "Multiple saved selectors resolve to one application property."
                    )
                resolved_selectors.add(resolved)
            if record is not None and prop is None:
                # The captured, CRC-checked directory declares the saved field
                # and datatype. Preserve it on that exact existing object even
                # when the archive elided the property. Never allocate an object
                # or infer a value from a model/default/property-name inventory.
                identifier = Unsigned(pid).encode()[0].app_to_context(0)
                added = _encode([identifier, OpeningTag(2)]) + value
                self.insertions.setdefault(record["offset"], []).append(added)
                self.parameters.append(
                    {
                        "class": cid,
                        "instance": resolved_instance,
                        "property": pid,
                        "changed": True,
                        "added": True,
                    }
                )
            if prop is not None:
                start, end = prop["value_start_offset"], prop["value_end_offset"]
                # A parameter must keep the property's native BACnet datatype.
                before = app.data[start:end]
                if not before or (before[0] >> 4) != (value[0] >> 4):
                    raise ValueError(
                        "Saved parameter datatype differs from its application property."
                    )
                if start in self.replacements:
                    raise ValueError(
                        "Multiple saved selectors resolve to one application property."
                    )
                self.replacements[start] = (end, value)
                self.parameters.append(
                    {
                        "class": cid,
                        "instance": resolved_instance,
                        "property": pid,
                        "changed": before != value,
                    }
                )
            offset += length
        if len(used) != len(dynamic):
            raise ValueError("Dynamic parameter storage contains unaccounted values.")
        self.static_sha256, self.dynamic_sha256 = sha(static), sha(dynamic)

    def compile(self, *, inspection_only=False):
        if self.box_flow_results and inspection_only is not True:
            raise ValueError(
                "The backup contains historical box flow test results. Local inspection is "
                "available. Restoration of these results after a transfer is unverified."
            )
        app = self.application
        output, previous_end = bytearray(app.data[:14]), 14
        for record in app.records:
            start, end = record["offset"], record["end_offset"]
            prefix = start - previous_end
            raw, cursor = bytearray(), start
            for position in sorted(p for p in self.replacements if start <= p < end):
                old_end, value = self.replacements[position]
                raw.extend(app.data[cursor:position])
                raw.extend(value)
                cursor = old_end
            raw.extend(app.data[cursor:end])
            if start in self.insertions:
                if raw[-1:] != b"\x1f":
                    raise ValueError("Saved property insertion requires a closed native record.")
                raw[-1:] = b"".join(self.insertions[start]) + b"\x1f"
            extended = prefix == 6 or len(raw) + 2 > 65535
            output.extend(
                b"\x00\x00" + struct.pack("<I", len(raw) + 6)
                if extended
                else struct.pack("<H", len(raw) + 2)
            )
            output.extend(raw)
            previous_end = end
        native = bytes(output)
        if app.compressed:
            compressor = zlib.compressobj(level=9, wbits=-15)
            result = (
                app.source[:10]
                + compressor.compress(native)
                + compressor.flush()
                + struct.pack("<II", zlib.crc32(native), len(native))
            )
        else:
            result = native
        checked = MoiIdentity(result)
        if checked.instance != app.instance or len(checked.records) != len(app.records):
            raise ValueError("Parameter merge changed the native application identity or records.")
        return result, {
            "source_sha256": app.source_sha256,
            "output_sha256": sha(result),
            "native_output_sha256": sha(native),
            "static_sha256": self.static_sha256,
            "dynamic_sha256": self.dynamic_sha256,
            "matched_parameters": len(self.parameters),
            **({"box_flow_results": self.box_flow_results} if self.box_flow_results else {}),
            "changed_parameters": [p for p in self.parameters if p["changed"]],
            "retained_runtime_parameters": self.retained_runtime_parameters,
            "vendor_runtime_required": False,
        }
