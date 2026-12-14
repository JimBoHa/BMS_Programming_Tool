# Retain the published pair tests with only the authored input builders
# from the occupancy branch. This integration has no occupancy writer.
import struct

from bacpypes3.primitivedata import BitString, CharacterString, ObjectIdentifier, Unsigned

from .test_controller_application import encoded, native_record
from .test_moi_parameters import parameters_source
from .test_superseded_inline_description import fixture


def files(*, duplicate=False, default=None, internal_input=False):
    base, directory, values = parameters_source(compressed=False)
    props = [
        (75, encoded(ObjectIdentifier((524, 17)))),
        (32527, encoded(CharacterString("controller/logic.524_17"))),
    ]
    if default is not None:
        props.append((3111, encoded(default)))
    module = native_record(524, 17, props)
    output = native_record(
        529,
        23,
        [
            (75, encoded(ObjectIdentifier((19, 23)))),
            (2390, encoded(CharacterString("EFF-OCC"))),
            (32527, encoded(CharacterString("controller/logic.524_17.19_23"))),
        ],
    )
    records = [module, output] + ([output] if duplicate else [])
    if internal_input:
        records.append(
            native_record(
                528,
                42,
                [
                    (75, encoded(ObjectIdentifier((19, 42)))),
                    (2390, encoded(CharacterString("EFF-OCC"))),
                    (32527, encoded(CharacterString("controller/logic.528_42"))),
                ],
            )
        )
    data = bytearray(base)
    struct.pack_into("<I", data, 10, struct.unpack_from("<I", data, 10)[0] + len(records))
    for record in records:
        data.extend(struct.pack("<H", len(record) + 2) + record)
    return {3: bytes(data), 11: directory, 12: values}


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
