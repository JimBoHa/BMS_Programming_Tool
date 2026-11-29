import struct

import pytest
from bacpypes3.primitivedata import CharacterString, ObjectIdentifier, Unsigned
from bms_tool import native_occupancy_default as occupancy

from .test_controller_application import encoded, native_record
from .test_native_occupancy_default import saved
from .test_occupancy_saved_output_restore import mask_row, sample
from .test_superseded_inline_description import fixture


def snapshot(*, extra_active=False, bad_tag=False, cid=526):
    data, _ = sample([mask_row(0x0F), mask_row(0x4F)])
    image = bytearray(data[3])
    record = native_record(cid, 83, [(75, encoded(ObjectIdentifier((2, 83))))])
    struct.pack_into("<I", image, 10, struct.unpack_from("<I", image, 10)[0] + 1)
    image.extend(struct.pack("<H", len(record) + 2) + record)
    _, _, _, entry = fixture(cid=cid)
    original = entry(0x0F, encoded(Unsigned(1) if bad_tag else CharacterString("Previous")))
    current = entry(0x4F, encoded(CharacterString("Current")))
    data[3] = bytes(image)
    data[11] += original + current + (current if extra_active else b"")
    return data


@pytest.mark.parametrize("cid", [526, 527])
def test_both_kinds_of_history_survive_an_occupancy_change_and_recovery(cid):
    before = snapshot(cid=cid)
    binding = occupancy.program_binding(before[3])
    assert occupancy.saved_setting(before, binding)["offset"] is None
    after = saved(before, 1)
    assert occupancy.verify_saved_change(before, after, binding, 1)["other_saved_bytes_identical"]
    assert occupancy.verify_saved_change(after, saved(before, 0), binding, 0)["saved"] == "Occupied"


@pytest.mark.parametrize("invalid", ["extra_active", "bad_tag"])
def test_unqualified_description_history_prevents_an_occupancy_change(invalid):
    source = snapshot(**{invalid: True})
    with pytest.raises(ValueError):
        occupancy.saved_setting(source, occupancy.program_binding(source[3]))


def test_an_unqualified_native_class_cannot_claim_an_analog_value_description():
    source = snapshot(cid=528)
    with pytest.raises(ValueError):
        occupancy.saved_setting(source, occupancy.program_binding(source[3]))
