import gzip
import struct

import pytest
from bacpypes3.primitivedata import BitString, ObjectIdentifier
from bms_tool.moi_identity import MoiIdentity
from bms_tool.moi_parameters import ParameterApplication
from bms_tool.native_parameter_qualification import qualify_parameter_additions

from .test_controller_application import encoded, native_record
from .test_moi_parameters import parameters_source


def fixture(
    payload, *, prop=721, cid=526, external=2, stored_type=2, existing=None, compressed=False
):
    base, directory, dynamic = parameters_source(compressed=False)
    attrs = [(75, encoded(ObjectIdentifier((external, 81))))]
    if existing is not None:
        attrs.append((721, existing))
    point = native_record(cid, 81, attrs)
    archive = bytearray(base)
    struct.pack_into("<I", archive, 10, struct.unpack_from("<I", archive, 10)[0] + 1)
    archive.extend(struct.pack("<H", len(point) + 2) + point)
    body = struct.pack(">IHBBH", (stored_type << 22) | 81, prop, 0x4F, 8, cid) + payload
    directory += struct.pack(">H", len(body) + 4) + body + b"\x35\x46"
    return (
        gzip.compress(bytes(archive), mtime=0) if compressed else bytes(archive),
        directory,
        dynamic,
    )


@pytest.mark.parametrize("compressed", [True, False])
@pytest.mark.parametrize("bits", [[0] * 16, [i in (0, 3, 7, 8, 15) for i in range(16)]])
@pytest.mark.parametrize("existing", [False, True])
def test_preserves_the_exact_sixteen_priority_bits(bits, compressed, existing):
    native = encoded(BitString(bits))
    previous = encoded(BitString([1] * 16)) if existing else None
    files = fixture(b"\x1e" + native + b"\x1f\0\0", existing=previous, compressed=compressed)
    output, summary = ParameterApplication(*files).compile()
    app = MoiIdentity(output)
    point = next(r for r in app.records if r["class_id"] == 526)
    prop = point["properties"][721]
    assert app.data[prop["value_start_offset"] : prop["value_end_offset"]] == native + b"\x2f"
    original = MoiIdentity(files[0])
    for before, after in zip(original.records[:-1], app.records[:-1], strict=True):
        if before is original.root:
            continue  # The fixture also has independent saved root updates.
        assert (
            original.data[before["offset"] : before["end_offset"]]
            == app.data[after["offset"] : after["end_offset"]]
        )
    if not existing:
        with pytest.raises(ValueError, match="Unqualified omitted application property"):
            qualify_parameter_additions(output, summary)


@pytest.mark.parametrize(
    "bad",
    [
        "other-property",
        "other-class",
        "other-object",
        "mismatched-selector",
        "other-release",
        "short-mask",
        "long-mask",
        "unused-bits",
        "extra-tag",
        "bad-padding",
        "wrong-group",
        "truncated",
        "bad-base",
    ],
)
def test_rejects_ambiguous_or_unqualified_mask_sources(bad):
    good = b"\x1e\x83\x00\x40\x11\x1f"
    shapes = {
        "short-mask": b"\x1e\x82\x00\x00\x1f",
        "long-mask": b"\x1e\x84\x00\x00\x00\x00\x1f",
        "unused-bits": b"\x1e\x83\x01\x00\x00\x1f",
        "extra-tag": good[:-1] + b"\x11\x1f",
        "bad-padding": good + b"\x01",
        "wrong-group": b"\x2e" + good[1:],
        "truncated": good[:-1],
    }
    archive, static, dynamic = fixture(
        shapes.get(bad, good),
        prop=725 if bad == "other-property" else 721,
        cid=527 if bad == "other-class" else 526,
        external=3 if bad == "other-object" else 2,
        stored_type=5 if bad == "mismatched-selector" else 2,
        existing=encoded(BitString([1] * 8)) if bad == "bad-base" else None,
    )
    if bad == "other-release":
        archive = archive.replace(b"\x0a\x10\x20\x2e\x21\x3e", b"\x0a\x10\x20\x2e\x21\x3c")
    with pytest.raises(ValueError):
        ParameterApplication(archive, static, dynamic).compile()
