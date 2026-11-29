import struct

import pytest
from bacpypes3.primitivedata import BitString, ObjectIdentifier
from bms_tool import native_occupancy_default as occupancy
from bms_tool.saved_output_restore import output_restore_pair

from .test_controller_application import encoded, native_record
from .test_native_occupancy_default import files, saved


def mask_row(flags, mask=b"\x10\x02", *, oid_type=1, pid=721, cid=251, datatype=8, payload=None):
    if payload is None:
        payload = b"\x1e\x83\x00" + mask + b"\x1f\x00\x00"
    return (
        struct.pack(">HIHBBH", 14 + len(payload), (oid_type << 22) | 34, pid, flags, datatype, cid)
        + payload
        + b"\x00\x00"
    )


def sample(rows, *, owner=True, external=1, base_bits=None):
    result = files()
    if owner:
        props = [(75, encoded(ObjectIdentifier((external, 34))))]
        if base_bits is not None:
            props.append((721, encoded(BitString(base_bits))))
        record = native_record(251, 34, props)
        app = bytearray(result[3])
        struct.pack_into("<I", app, 10, struct.unpack_from("<I", app, 10)[0] + 1)
        app.extend(struct.pack("<H", len(record) + 2) + record)
        result[3] = bytes(app)
    offset = len(result[11])
    result[11] += b"".join(rows)
    return result, offset


@pytest.mark.parametrize("base_bits", [None, [0, 1] * 8])
def test_occupancy_update_and_recovery_preserve_both_copies(base_bits):
    old = mask_row(0x0F, b"\x00\x01")
    active = mask_row(0x4F, b"\x80\x00")
    before, start = sample([old, active], base_bits=base_bits)
    assert output_restore_pair(before[3], before[11], start) == (b"\x00\x01", b"\x80\x00")
    binding = occupancy.program_binding(before[3])
    after = saved(before, 1)
    assert occupancy.verify_saved_change(before, after, binding, 1)["other_saved_bytes_identical"]
    assert occupancy.verify_saved_change(after, saved(before, 0), binding, 0)["saved"] == "Occupied"
    changed, _ = sample([old, mask_row(0x4F, b"\x00\x01")], base_bits=base_bits)
    with pytest.raises(ValueError, match="Additional saved configuration"):
        occupancy.verify_saved_change(before, saved(changed, 1), binding, 1)


@pytest.mark.parametrize(
    "rows,kwargs",
    [
        ([mask_row(0x0F)], {}),
        ([mask_row(0x4F), mask_row(0x0F)], {}),
        ([mask_row(0x0F), mask_row(0x4F), mask_row(0x4F)], {}),
        ([mask_row(0x0F), mask_row(0x4F, pid=28), mask_row(0x4F)], {}),
        ([mask_row(0x0F), mask_row(0x4F, oid_type=2)], {}),
        ([mask_row(0x0F), mask_row(0x4F, cid=526)], {}),
        ([mask_row(0x0F), mask_row(0x4F, datatype=7)], {}),
        ([mask_row(0x0F, pid=28), mask_row(0x4F, pid=28)], {}),
        ([mask_row(0x0F), mask_row(0x4F)], {"owner": False}),
        ([mask_row(0x0F), mask_row(0x4F)], {"external": 2}),
        ([mask_row(0x0F), mask_row(0x4F)], {"base_bits": [0] * 8}),
        ([mask_row(0x0F, payload=b"\x1e\x83\x01\x00\x00\x1f"), mask_row(0x4F)], {}),
        ([mask_row(0x0F), mask_row(0x4F, payload=b"\x1e\x83\x00\x00\x00\x1f\x01")], {}),
        ([mask_row(0x0F), mask_row(0x4F)[:-1]], {}),
    ],
)
def test_ambiguous_owner_history_or_mask_framing_blocks_the_review(rows, kwargs):
    before, _ = sample(rows, **kwargs)
    with pytest.raises(ValueError):
        occupancy.saved_setting(before, occupancy.program_binding(before[3]))


def test_other_application_formats_remain_unqualified():
    before, _ = sample([mask_row(0x0F), mask_row(0x4F)])
    before[3] = before[3].replace(b"\x0a\x10\x20\x2e\x21\x3e", b"\x0a\x10\x20\x2e\x21\x3c")
    with pytest.raises(ValueError, match="Unqualified application format"):
        occupancy.saved_setting(before, occupancy.program_binding(before[3]))
