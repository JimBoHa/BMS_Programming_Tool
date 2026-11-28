"""Decode the native Analog Value command-restore priority mask."""


def command_restore_mask(app, record, oid, data):
    instance = oid & 4194303
    if (
        (app.reader.scalar(app.root, 4128), app.reader.scalar(app.root, 4129)) != (62, 62)
        or oid >> 22 != 2
        or record is None
        or record["class_id"] != 526
        or app.reader.scalar(record, 75) != f"analog-value,{instance}"
    ):
        raise ValueError("Unqualified object or application format for a command-restore mask.")

    # Context 1 encloses one BACnet BitString: zero unused bits, two data octets.
    if len(data) < 6 or data[:3] != bytes([0x1E, 0x83, 0]) or data[5] != 0x1F or any(data[6:]):
        raise ValueError("The command-restore mask must contain exactly 16 priority bits.")
    existing = record["properties"].get(721)
    if existing:
        start, end = existing["value_start_offset"], existing["value_end_offset"]
        raw = app.data[start:end]
        if len(raw) != 5 or raw[:2] != bytes([0x83, 0]) or raw[-1] != 0x2F:
            raise ValueError("The application has a different command-restore mask encoding.")
    return data[1:5] + bytes([0x2F])
