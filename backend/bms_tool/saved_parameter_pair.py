"""Resolve two adjacent saved versions of one parameter on an exact native object."""

from .moi_identity import MoiIdentity


def retained_pair(application, directory, offset, native_class, datatype):
    selector = directory[offset + 2 : offset + 8]
    oid = int.from_bytes(selector[:4], "big")
    instance = oid & 0x3FFFFF
    matching = []
    pos = 0
    while pos < len(directory):
        size = int.from_bytes(directory[pos : pos + 2], "big")
        if size < 14 or pos + size > len(directory):
            raise ValueError("Invalid saved parameter directory framing.")
        row = directory[pos : pos + size]
        other_oid = int.from_bytes(row[2:6], "big")
        cid = int.from_bytes(row[10:12], "big")
        same_native_owner = cid == native_class and (other_oid & 0x3FFFFF) == instance
        if row[6:8] == selector[4:] and (other_oid == oid or same_native_owner):
            if row[2:8] != selector or row[9] != datatype or cid != native_class:
                raise ValueError("Conflicting saved parameter selector, native class or datatype.")
            matching.append((pos, row))
        pos += size
    if len(matching) != 2:
        raise ValueError("Exactly one inactive and one active parameter record are required.")
    (first, inactive), (second, active) = matching
    if (
        first != offset
        or second != first + len(inactive)
        or (inactive[8], active[8]) != (0x0F, 0x4F)
    ):
        raise ValueError("The active record must immediately follow its inactive copy.")
    image = MoiIdentity(application)
    header = (native_class << 22) | instance
    owners = [
        record
        for record in image.records
        if int.from_bytes(image.data[record["offset"] + 6 : record["offset"] + 10], "big") == header
    ]
    if len(owners) != 1 or owners[0]["class_id"] != native_class:
        raise ValueError("The retained parameter pair has no unique native owner.")
    return image, owners[0], inactive, active
