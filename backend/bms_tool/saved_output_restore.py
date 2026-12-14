"""Identify an inactive and active pair of saved Analog Output restore-priority masks."""

from .saved_parameter_pair import retained_pair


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

    image, owner, inactive, active = retained_pair(application, directory, offset, 251, 8)
    if image.summary()["format_versions"] != {"acs": 62, "dmcs": 62}:
        raise ValueError("Unqualified application format for saved output restore masks.")
    if image.reader.scalar(owner, 75) != f"analog-output,{instance}":
        raise ValueError(
            "The saved restore masks have no matching Analog Output in the application."
        )
    prop = owner["properties"].get(721)
    if prop:
        raw = image.data[prop["value_start_offset"] : prop["value_end_offset"]]
        if len(raw) != 5 or raw[:2] != b"\x83\x00" or raw[-1] != 0x2F:
            raise ValueError("The application output uses a different priority mask encoding.")
    return _mask(inactive), _mask(active)
