import struct

import pytest
from bacpypes3.primitivedata import CharacterString, Unsigned
from bms_tool.moi_identity import MoiIdentity, sha
from bms_tool.moi_parameters import ParameterApplication
from bms_tool.native_parameter_qualification import qualify_parameter_additions

from .test_controller_application import encoded
from .test_moi_parameters import parameters_source


def saved_location(value, *, root_class=194, other_owner=False, amend_release=False):
    source, directory, dynamic = parameters_source(cid=root_class, compressed=False)
    if amend_release:
        acs = bytes.fromhex("0a10202e213e")
        assert source.count(acs) == 1
        source = source.replace(acs, bytes.fromhex("0a10202e213c"))
    owner, instance, kind = (200, 40, 200) if other_owner else (root_class, 5136, 8)
    fields = struct.pack(">IHBBH", kind << 22 | instance, 58, 0x4F, 7, owner)
    fields += b"\x1e" + value + b"\x1f\0\0"
    entry = struct.pack(">H", len(fields) + 4) + fields + b"\xaa\xbb"
    return ParameterApplication(source, directory + entry, dynamic).compile()


@pytest.mark.parametrize("text", ["", "Equipment room", "Étage nord"])
def test_omitted_device_location_preserves_the_typed_text(text):
    image, report = saved_location(encoded(CharacterString(text)))
    assert qualify_parameter_additions(image, report)["qualified_fields"] == 1
    app = MoiIdentity(image)
    assert app.reader.scalar(app.root, 58) == text
    assert app.reader.scalar(app.root, 75) == f"device,{app.instance}"
    assert report["output_sha256"] == sha(image)


@pytest.mark.parametrize(
    "value,options",
    [
        (encoded(Unsigned(8)), {}),
        (encoded(CharacterString("One")) + encoded(CharacterString("Two")), {}),
        (encoded(CharacterString("Other")), {"root_class": 470}),
        (encoded(CharacterString("Other")), {"other_owner": True}),
        (encoded(CharacterString("Other")), {"amend_release": True}),
    ],
)
def test_omitted_location_requires_original_owner_format_and_one_string(value, options):
    with pytest.raises(ValueError, match="Location|Unqualified"):
        image, report = saved_location(value, **options)
        qualify_parameter_additions(image, report)
