import gzip
import struct

import pytest
from bacpypes3.primitivedata import CharacterString, ObjectIdentifier, Unsigned
from bms_tool.moi_identity import MoiIdentity, sha
from bms_tool.moi_parameters import ParameterApplication

from .test_controller_application import encoded, native_record
from .test_moi_parameters import parameters_source


def fixture(*, kind=2, cid=526, external=2, compressed=False):
    archive, directory, dynamic = parameters_source(compressed=False)
    point = native_record(cid, 83, [(75, encoded(ObjectIdentifier((external, 83))))])
    image = bytearray(archive)
    struct.pack_into("<I", image, 10, struct.unpack_from("<I", image, 10)[0] + 1)
    image.extend(struct.pack("<H", len(point) + 2) + point)
    object_id = (kind << 22) | 83

    def entry(flags, data, *, prop=28, storage=7):
        body = struct.pack(">IHBBH", object_id, prop, flags, storage, cid)
        body += b"\x1e" + data + b"\x1f\0\0\0\0"
        return struct.pack(">H", len(body) + 4) + body + b"\xaa\xbb"

    return (
        gzip.compress(bytes(image), mtime=0) if compressed else bytes(image),
        directory,
        dynamic,
        entry,
    )


@pytest.mark.parametrize("saved", ["", "Current label"])
@pytest.mark.parametrize("compressed", [False, True])
def test_only_the_active_description_enters_the_effective_program(saved, compressed):
    archive, directory, dynamic, entry = fixture(compressed=compressed)
    past = entry(0x0F, encoded(CharacterString("Previous label")))
    current = entry(0x4F, encoded(CharacterString(saved)))
    result, report = ParameterApplication(archive, directory + past + current, dynamic).compile()
    expected, _ = ParameterApplication(archive, directory + current, dynamic).compile()
    assert MoiIdentity(result).data == MoiIdentity(expected).data
    image = MoiIdentity(result)
    point = next(r for r in image.records if r["class_id"] == 526)
    assert image.reader.scalar(point, 28) == saved
    (receipt,) = report["retained_runtime_parameters"]
    assert (receipt["role"], receipt["directory_sha256"]) == (
        "superseded-inline-description",
        sha(past),
    )
    assert report["static_sha256"] == sha(directory + past + current)


@pytest.mark.parametrize(
    "bad",
    [
        "orphan",
        "different-property",
        "different-storage",
        "two-active",
        "two-inactive",
        "extra-scalar",
        "wrong-tag",
        "truncated",
        "wrong-class",
        "wrong-bacnet-type",
        "mismatched-object",
        "other-release",
    ],
)
def test_history_needs_one_matching_well_formed_active_description(bad):
    archive, directory, dynamic, entry = fixture(
        cid=528 if bad == "wrong-class" else 526,
        kind=3 if bad == "wrong-bacnet-type" else 2,
        external=5 if bad == "mismatched-object" else 2,
    )
    if bad == "other-release":
        archive = archive.replace(b"\x0a\x10\x20\x2e\x21\x3e", b"\x0a\x10\x20\x2e\x21\x3c")
    text = encoded(CharacterString("applied"))
    retained = entry(0x0F, encoded(Unsigned(9)) if bad == "wrong-tag" else text)
    active = entry(
        0x4F,
        text * 2 if bad == "extra-scalar" else text,
        prop=77 if bad == "different-property" else 28,
        storage=24 if bad == "different-storage" else 7,
    )
    pair = {
        "orphan": retained,
        "two-active": retained + active + active,
        "two-inactive": retained + retained + active,
        "truncated": retained + active[:-1],
    }.get(bad, retained + active)
    with pytest.raises(ValueError):
        ParameterApplication(archive, directory + pair, dynamic).compile()
