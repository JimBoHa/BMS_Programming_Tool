"""Identify an inactive and active pair of saved Analog Output restore-priority masks."""

from .moi_identity import MoiIdentity


def _mask(entry):
    payload = entry[12:-2]
    if len(payload) < 6 or payload[:3] != b"\x1e\x83\x00" or payload[5] != 0x1F or any(payload[6:]):
        raise ValueError("An output restore mask must contain exactly 16 priority bits.")
    return payload[3:5]


def output_restore_pair(application, directory, offset):
    """Validate the directory owner, both records and their one adjacent active selection."""
    selector = directory[offset + 2 : offset + 8]
    oid = int.from_bytes(selector[:4], "big")
    instance = oid & 0x3FFFFF
    if oid >> 22 != 1 or int.from_bytes(selector[4:], "big") != 721:
        raise ValueError("Unrecognized inactive saved output parameter.")

    matching = []
    pos = 0
    while pos < len(directory):
        size = int.from_bytes(directory[pos : pos + 2], "big")
        if size < 14 or pos + size > len(directory):
            raise ValueError("Invalid saved output directory framing.")
        row = directory[pos : pos + size]
        other_oid = int.from_bytes(row[2:6], "big")
        same_native_owner = (
            int.from_bytes(row[10:12], "big") == 251 and (other_oid & 0x3FFFFF) == instance
        )
        if row[6:8] == selector[4:] and (other_oid == oid or same_native_owner):
            if row[2:8] != selector or row[9:12] != b"\x08\x00\xfb":
                raise ValueError("Conflicting saved output restore mask selector or datatype.")
            matching.append((pos, row))
        pos += size
    if len(matching) != 2:
        raise ValueError("A saved output restore mask requires one inactive and one active copy.")
    (first, inactive), (second, active) = matching
    if (
        first != offset
        or second != first + len(inactive)
        or (inactive[8], active[8]) != (0x0F, 0x4F)
    ):
        raise ValueError(
            "The active output restore mask must immediately follow its inactive copy."
        )

    image = MoiIdentity(application)
    if image.summary()["format_versions"] != {"acs": 62, "dmcs": 62}:
        raise ValueError("Unqualified application format for saved output restore masks.")
    header = (251 << 22) | instance
    owners = [
        record
        for record in image.records
        if int.from_bytes(image.data[record["offset"] + 6 : record["offset"] + 10], "big") == header
    ]
    if (
        len(owners) != 1
        or owners[0]["class_id"] != 251
        or image.reader.scalar(owners[0], 75) != f"analog-output,{instance}"
    ):
        raise ValueError(
            "The saved restore masks have no matching Analog Output in the application."
        )
    prop = owners[0]["properties"].get(721)
    if prop:
        raw = image.data[prop["value_start_offset"] : prop["value_end_offset"]]
        if len(raw) != 5 or raw[:2] != b"\x83\x00" or raw[-1] != 0x2F:
            raise ValueError("The application output uses a different priority mask encoding.")
    return _mask(inactive), _mask(active)
