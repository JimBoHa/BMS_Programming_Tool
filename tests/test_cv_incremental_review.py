"""Authored CV fixtures for offline paired-output inventory and conflicts."""

import pytest
from bacpypes3.primitivedata import CharacterString, Enumerated, ObjectIdentifier, Real, Unsigned
from bms_tool.moi_identity import MoiIdentity
from bms_tool.native_cv_replacement import prepare
from bms_tool.native_inputs import archive
from bms_tool.native_output_points import bindings

from .test_controller_application import encoded, native_record
from .test_native_cv_replacement import fixture


def incremental(number=700, changes=None):
    props = {
        32527: CharacterString(f"8-1/1_{number}"),
        75: ObjectIdentifier((1, number)),
        2390: CharacterString(f"Actuator {number}"),
        31: CharacterString("BO OUT2,BO OUT3"),
        990: Unsigned(2),
        991: Unsigned(3),
        117: Enumerated(98),
        661: Enumerated(5),
        3478: Real(75),
    }
    props.update(changes or {})
    return native_record(251, number, [(k, encoded(v)) for k, v in props.items() if v is not None])


def insert(program, *extra):
    rows = [program.data[r["offset"] : r["end_offset"]] for r in program.records]
    return archive(program, [*rows[:-1], *extra, rows[-1]])


def test_review_reserves_both_slots_and_preserves_integral_damper():
    files, target, program = fixture()
    damper = incremental(
        701, {31: CharacterString("BO1-Int,BO2-Int"), 990: Unsigned(6), 991: Unsigned(7)}
    )
    image = insert(program, incremental(), damper)
    result, review = prepare(files, target, image)
    assert image == result
    slots = review["terminals"]
    assert slots["OUT2"] == slots["OUT3"]
    assert slots["OUT2"]["object"] == "analog-output,700"
    assert slots["OUT6"] == slots["OUT7"]
    assert slots["OUT6"]["object"] == "analog-output,701"
    assert slots["OUT4"]["type"] == 239
    assert not review["controller_writes"]
    with pytest.raises(ValueError, match="unqualified paired output"):
        bindings(MoiIdentity(image))


@pytest.mark.parametrize("pin", [2, 3])
def test_both_sides_block_individual_owners(pin):
    files, target, program = fixture()
    relay = native_record(
        239,
        702,
        [
            (32527, encoded(CharacterString("8-1/4_702"))),
            (75, encoded(ObjectIdentifier((4, 702)))),
            (31, encoded(CharacterString(f"BO OUT{pin}"))),
            (990, encoded(Unsigned(pin))),
        ],
    )
    for rows in [(relay, incremental()), (incremental(), relay)]:
        with pytest.raises(ValueError, match="More than one point"):
            prepare(files, target, insert(program, *rows))


@pytest.mark.parametrize(
    "changes",
    [
        {991: None},
        {990: Unsigned(3), 991: Unsigned(2)},
        {31: CharacterString("BO OUT2,BO OUT4")},
        {991: Enumerated(3)},
        {519: Unsigned(4)},
        {75: ObjectIdentifier((1, 712))},
        {117: Enumerated(95)},
        {661: Unsigned(5)},
        {661: Enumerated(2)},
        {3478: Unsigned(60)},
        {3478: Real(0)},
        {3478: Real(-1)},
        {3478: Real(float("inf"))},
        {3478: Real(float("nan"))},
    ],
)
def test_unqualified_pair_stops_review(changes):
    files, target, program = fixture()
    with pytest.raises(ValueError):
        prepare(files, target, insert(program, incremental(changes=changes)))
