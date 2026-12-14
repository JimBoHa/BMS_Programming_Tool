"""Retained defaults for multistate objects with an explicit occupancy state definition."""

import struct

import pytest
from bacpypes3.primitivedata import CharacterString, Enumerated, ObjectIdentifier, Unsigned
from bms_tool.moi_identity import MoiIdentity
from bms_tool.moi_parameters import ParameterApplication
from bms_tool.mstp import header_crc
from bms_tool.native_parameter_qualification import qualify_parameter_additions

from .test_controller_application import encoded, native_record


def rebuild(cid, pid, state, *, versions=(62, 62), external=19, count=4, enum_set=345, kind=9):
    root = native_record(
        194,
        101,
        [
            (75, encoded(ObjectIdentifier((8, 101)))),
            (32527, encoded(CharacterString("controller"))),
            (2390, encoded(CharacterString("Authored unit"))),
            (70, encoded(CharacterString("Authored model"))),
            (4128, encoded(Unsigned(versions[0]))),
            (4129, encoded(Unsigned(versions[1]))),
        ],
    )
    fields = [
        (75, encoded(ObjectIdentifier((external, 201)))),
        (32527, encoded(CharacterString("controller/state"))),
        (74, encoded(Unsigned(count))),
    ]
    if enum_set is not None:
        fields.append((931, encoded(Enumerated(enum_set))))
    record = native_record(cid, 201, fields)
    program = struct.pack("<6sHHI", bytes.fromhex("02004D4F4900"), 194, 1, 2)
    program += b"".join(struct.pack("<H", len(r) + 2) + r for r in (root, record))
    slot = struct.pack(">HIHBBHHH", 16, cid << 22 | 201, pid, 0x6F, kind, cid, 0, 0)
    value = state.to_bytes(2, "big")
    saved = value + bytes([header_crc(value) ^ 255])
    return ParameterApplication(program, slot, saved).compile()


@pytest.mark.parametrize("cid,pid", [(141, 104), (529, 3113)])
@pytest.mark.parametrize("state", range(4))
def test_preserves_saved_native_occupancy_default(cid, pid, state):
    data, changes = rebuild(cid, pid, state)
    assert qualify_parameter_additions(data, changes)["qualified_fields"] == 1
    record = next(r for r in MoiIdentity(data).records if r["class_id"] == cid)
    assert record["properties"][pid]["scalar"] == {"datatype": "Enumerated", "value": state}


@pytest.mark.parametrize("cid,pid", [(141, 104), (529, 3113)])
@pytest.mark.parametrize(
    "state,options",
    [
        (4, {}),
        (0, {"enum_set": None}),
        (1, {"enum_set": 346}),
        (1, {"count": 5}),
        (1, {"external": 2}),
        (1, {"kind": 18}),
        (1, {"versions": (60, 60)}),
        (1, {"versions": (62, 60)}),
        (1, {"versions": (66, 65)}),
    ],
)
def test_rejects_unqualified_default_domains(cid, pid, state, options):
    data, changes = rebuild(cid, pid, state, **options)
    with pytest.raises(
        ValueError, match="Unqualified|outside its enumeration|application datatype"
    ):
        qualify_parameter_additions(data, changes)


@pytest.mark.parametrize("selector", [74, 75, 931])
def test_changed_state_declarations_cannot_qualify_their_own_default(selector):
    data, changes = rebuild(141, 104, 1)
    changes["changed_parameters"].append(
        {"class": 141, "instance": 201, "property": selector, "added": False}
    )
    with pytest.raises(ValueError, match="multistate default definition"):
        qualify_parameter_additions(data, changes)
