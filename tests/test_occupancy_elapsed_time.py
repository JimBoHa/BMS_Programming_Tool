import struct
from types import SimpleNamespace

import pytest
from bacpypes3.primitivedata import CharacterString, ObjectIdentifier, Unsigned
from bms_tool import occupancy_elapsed_time as timer
from bms_tool.mstp import header_crc

from .test_controller_application import encoded, native_record
from .test_native_occupancy_default import files


def raw_time(seconds):
    raw = seconds.to_bytes(4, "big")
    return raw + bytes([header_crc(raw) ^ 255])


def counter_files(*, duplicate=False, owner_class=242, saved_class=242, object_type=3):
    source = files()
    value = ObjectIdentifier((object_type, 38))
    point = native_record(
        owner_class,
        38,
        [
            (75, encoded(value)),
            (2390, encoded(CharacterString("Equipment status"))),
            (32527, encoded(CharacterString("controller/inputs.status"))),
        ],
    )
    image = bytearray(source[3])
    struct.pack_into("<I", image, 10, struct.unpack_from("<I", image, 10)[0] + 1)
    image.extend(struct.pack("<H", len(point) + 2) + point)
    row = struct.pack(
        ">HIHBBHHH", 16, object_type << 22 | 38, 33, 0xEF, 2, saved_class, len(source[12]), 0
    )
    return {
        3: bytes(image),
        11: source[11] + row * (2 if duplicate else 1),
        12: source[12] + raw_time(80),
    }


def with_time(source, offset, elapsed):
    return {**source, 12: source[12][:offset] + raw_time(elapsed) + source[12][offset + 5 :]}


@pytest.mark.parametrize(
    "options", [{"duplicate": True}, {"owner_class": 243}, {"saved_class": 243}, {"object_type": 5}]
)
def test_counter_requires_unique_known_binary_input_and_native_class(options):
    assert timer.selected_counter(counter_files(**options)) is None


@pytest.mark.parametrize("damage", ["checksum", "owner", "offset"])
def test_counter_rejects_corruption(damage):
    data = counter_files()
    if damage == "checksum":
        data[12] = data[12][:-1] + bytes([data[12][-1] ^ 1])
    elif damage == "offset":
        data[11] = data[11][:-4] + bytes.fromhex("ffff0000")
    else:
        data[3] = data[3].replace(
            (242 << 22 | 38).to_bytes(4, "big"), (242 << 22 | 39).to_bytes(4, "big"), 1
        )
    assert timer.selected_counter(data) is None


@pytest.mark.parametrize(
    "fault",
    ["none", "other-object", "wrong-name", "faulted", "overridden", "offline", "wrong-type"],
)
async def test_individual_property_fallback_checks_identity_and_quality(monkeypatch, fault):
    point = timer.selected_counter(counter_files())

    async def no_group(*args):
        return None

    fields = {
        75: point["object"],
        77: point["name"],
        81: False,
        103: 0,
        111: (0, 0, 0, 0),
        33: Unsigned(90),
    }
    changes = {
        "other-object": (75, "binary-input,39"),
        "wrong-name": (77, "Other"),
        "faulted": (103, 1),
        "overridden": (111, (0, 0, 1, 0)),
        "offline": (81, True),
        "wrong-type": (33, 90),
    }
    if fault in changes:
        field, value = changes[fault]
        fields[field] = value

    async def read(session, oid, field):
        assert oid == point["object"]
        return fields[field]

    monkeypatch.setattr(timer.native, "read_property_group", no_group)
    service = SimpleNamespace(
        files=SimpleNamespace(ordinary_read_exchange=None), path=SimpleNamespace(_read=read)
    )
    if fault == "none":
        assert (await timer.observe(service, {}, point))["seconds"] == 90
    else:
        with pytest.raises(ValueError, match="identity, quality or counter"):
            await timer.observe(service, {}, point)
