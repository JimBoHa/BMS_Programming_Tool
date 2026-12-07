"""Preserve a retained occupancy fallback in each qualified native data model."""

import struct

import pytest
from bacpypes3.primitivedata import CharacterString, ObjectIdentifier, Unsigned
from bms_tool.moi_identity import MoiIdentity
from bms_tool.moi_parameters import ParameterApplication
from bms_tool.mstp import header_crc
from bms_tool.native_parameter_qualification import qualify_parameter_additions

from .test_controller_application import encoded, native_record


def retained_fallback(code, *, versions=(62, 62), module_class=524, property_id=3111, kind=9):
    root = native_record(
        194,
        101,
        [
            (75, encoded(ObjectIdentifier((8, 101)))),
            (32527, encoded(CharacterString("controller"))),
            (2390, encoded(CharacterString("Authored controller"))),
            (70, encoded(CharacterString("Authored model"))),
            (4128, encoded(Unsigned(versions[0]))),
            (4129, encoded(Unsigned(versions[1]))),
        ],
    )
    module = native_record(
        module_class, 201, [(32527, encoded(CharacterString("controller/occupancy")))]
    )
    program = struct.pack("<6sHHI", b"\x02\x00MOI\x00", 194, 1, 2)
    for record in (root, module):
        program += struct.pack("<H", len(record) + 2) + record
    slot = struct.pack(
        ">HIHBBHHH", 16, module_class << 22 | 201, property_id, 0x6F, kind, module_class, 0, 0
    )
    value = code.to_bytes(2, "big")
    saved = value + bytes([header_crc(value) ^ 255])
    return ParameterApplication(program, slot, saved).compile()


@pytest.mark.parametrize("state", range(4))
@pytest.mark.parametrize("versions", [(60, 60), (62, 62), (66, 65), (67, 65)])
def test_saved_fallback_round_trips_its_exact_state(state, versions):
    output, changes = retained_fallback(state, versions=versions)
    assert qualify_parameter_additions(output, changes)["qualified_fields"] == 1
    app = MoiIdentity(output)
    (module,) = (r for r in app.records if r["class_id"] == 524)
    assert module["properties"][3111]["scalar"] == {"datatype": "Enumerated", "value": state}


@pytest.mark.parametrize(
    "code,options",
    [
        (4, {}),  # Default Occupancy has four states.
        (255, {}),
        (1, {"kind": 18}),  # UnsignedShort has the same storage width.
        (1, {"property_id": 3112}),
        (1, {"module_class": 525}),
        (4, {"versions": (60, 60)}),
        (1, {"versions": (60, 60), "kind": 18}),
        (1, {"versions": (61, 61)}),
        (1, {"versions": (62, 60)}),
        (1, {"versions": (66, 66)}),
        (1, {"versions": (68, 65)}),
        (4, {"versions": (66, 65)}),
        (4, {"versions": (67, 65)}),
        (1, {"versions": (66, 65), "kind": 18}),
        (1, {"versions": (67, 65), "kind": 18}),
    ],
)
def test_unknown_domain_datatype_or_release_stays_unqualified(code, options):
    output, changes = retained_fallback(code, **options)
    with pytest.raises(
        ValueError, match="Default Occupancy|Unqualified omitted|qualified application datatype"
    ):
        qualify_parameter_additions(output, changes)


@pytest.mark.parametrize("versions", [(66, 65), (67, 65)])
@pytest.mark.parametrize("format_property", [4128, 4129])
def test_saved_format_change_cannot_qualify_the_fallback(versions, format_property):
    output, changes = retained_fallback(1, versions=versions)
    changes["changed_parameters"].append(
        {"class": 194, "instance": 101, "property": format_property}
    )
    with pytest.raises(ValueError, match="saved format change"):
        qualify_parameter_additions(output, changes)
