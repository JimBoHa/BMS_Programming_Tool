"""Small, authored records. No controller projects or field data are included."""

import pytest
from bms_tool.caf import CafArchive
from bms_tool.caf_hardware import CafHardwareBindings

from tests.test_caf_hardware import fixture, fixture_xml, move


def output(cls, oid, num, name, label, slot, other=""):
    ref = f"8-1/{oid}_{num}"
    return f"""<object classid="{cls}" classVersion="1.0" ref="{ref}" objectid="{num}">
    <property id="75"><data><BACoid id="{oid}">{num}</BACoid></data></property>
    <property id="32527"><data><string>{ref}</string></data></property>
    <property id="2390"><data><string>{name}</string></data></property>
    <property id="31"><data><string>{label}</string></data></property>
    <property id="990"><data><unsignedByte>{slot}</unsignedByte></data></property>
    {other}</object>"""


def cv_xml(extra=""):
    outputs = output(239, 4, 40, "Relay", "BO OUT1", 1) + output(241, 1, 50, "Valve", "CO OUT1", 4)
    fixed = output(
        251,
        1,
        60,
        "Integrated",
        "BO1-Int,BO2-Int",
        6,
        '<property id="991"><data><unsignedByte>7</unsignedByte></data></property>',
    )
    fixed = fixed.replace(
        "<data><string>BO1-Int,BO2-Int</string></data>",
        "<data><string>BO1-Int,BO2-Int</string></data>" * 2,
    )
    return fixture_xml("M4-CVM03050-0", outputs + fixed + extra).replace(
        b"<string>10.2</string></data></property>",
        b"<string>10.6</string></data></property>"
        b'<property id="4128"><data><unsignedByte>67</unsignedByte></data></property>'
        b'<property id="4129"><data><unsignedByte>65</unsignedByte></data></property>',
    )


def edit(caf, ref, start, end):
    h = CafHardwareBindings(caf)
    req = move(caf, ref, start, end)
    p = h.preview(req)
    return h.export({**req, "plan_sha256": p["plan_sha256"]})


def test_cv_local_points_keep_separate_input_and_output_numbers():
    caf = fixture(cv_xml())
    inv = CafHardwareBindings(caf).summary()
    assert inv["supported"], inv["errors"]
    assert inv["unassigned_slots"] == [3]
    assert [(o["slot"], o["device_type"], o["candidates"]) for o in inv["outputs"]] == [
        (1, "BO OUT1", [2, 3]),
        (4, "CO OUT1", [5]),
    ]
    for ref, start, end, label in [
        ("8-1/3_20", 2, 3, "UI IN3"),
        ("8-1/4_40", 1, 2, "BO OUT2"),
        ("8-1/1_50", 4, 5, "CO OUT2"),
    ]:
        result, plan = edit(caf, ref, start, end)
        assert [c["property"] for c in plan["changes"]] == [519 if end == 3 else 990, 31]
        assert plan["changes"][1]["value"] == label
        assert not plan["native_download"] and plan["offline_only"]
        changed = CafArchive(result)
        assert edit(changed, ref, end, start)[0] == caf.original
        caf = changed


@pytest.mark.parametrize(
    "ref,start,end",
    [
        ("8-1/4_40", 1, 4),
        ("8-1/1_50", 4, 3),
        ("8-1/1_50", 4, 6),
        ("8-1/1_60", 6, 5),
        ("8-1/1_50", 5, 4),
    ],
)
def test_cv_blocks_cross_mode_internal_and_stale_moves(ref, start, end):
    with pytest.raises(ValueError):
        edit(fixture(cv_xml()), ref, start, end)


@pytest.mark.parametrize(
    "needle,replacement",
    [
        (b">10.6<", b">10.7<"),
        (b">67<", b">66<"),
        (b">65<", b">64<"),
        (b">CO OUT1<", b">CO OUT2<"),
        (b">BO OUT1<", b">CO OUT1<"),
        (b'property id="990"', b'property id="0990"'),
        (b">7<", b">5<"),
        (b'classid="241"', b'classid="999"'),
        (b'objectid="40"', b'objectid="35"'),
        (b'classid="251"', b'classid="0251"'),
        (b"M4-CVM03050-0", b"MS-VMA1630-0"),
    ],
)
def test_cv_rejects_unknown_or_inconsistent_slots(needle, replacement):
    assert needle in cv_xml()
    assert not CafHardwareBindings(fixture(cv_xml().replace(needle, replacement))).summary()[
        "supported"
    ]


def test_cv_never_overwrites_an_occupied_output():
    caf = fixture(cv_xml(output(239, 4, 41, "Extra", "BO OUT2", 2)))
    assert CafHardwareBindings(caf).summary()["outputs"][0]["candidates"] == [3]
    with pytest.raises(ValueError):
        edit(caf, "8-1/4_40", 1, 2)
    assert not CafHardwareBindings(
        fixture(cv_xml(output(239, 4, 41, "Extra", "BO OUT1", 1)))
    ).summary()["supported"]


def test_cv_no_changes_are_written_without_the_exact_plan():
    caf = fixture(cv_xml())
    h = CafHardwareBindings(caf)
    req = move(caf, "8-1/4_40", 1, 2)
    plan = h.preview(req)
    with pytest.raises(ValueError, match="plan changed"):
        h.export({**req, "destination_slot": 3, "plan_sha256": plan["plan_sha256"]})
    assert edit(caf, "8-1/4_40", 1, 1)[0] == caf.original


def test_cv_resaved_damper_label_is_accepted_but_conflicting_values_are_not():
    label = b"<data><string>BO1-Int,BO2-Int</string></data>"
    assert cv_xml().count(label) == 2
    single = fixture(cv_xml().replace(label * 2, label))
    edited, _ = edit(single, "8-1/4_40", 1, 3)
    assert CafArchive(edited).xml.count(label) == 1
    conflict = fixture(cv_xml().replace(label, b"<data><string>BO OUT3</string></data>", 1))
    assert not CafHardwareBindings(conflict).summary()["supported"]


def mapped_sensor():
    def node(ref, cid, oid, n, content):
        return f"""<object classid="{cid}" classVersion="1.0" ref="{ref}" objectid="{n}">
        <property id="32527"><data><string>{ref}</string></data></property>
        <property id="75"><data><BACoid id="{oid}">{n}</BACoid></data></property>
        {content}</object>"""

    bus = node(
        "8-1/307_2",
        307,
        307,
        2,
        '<property id="1180"><data><unsignedByte>1</unsignedByte></data></property>',
    )
    prefix = "8-1/307_2.910_80"
    sensor = node(
        prefix,
        910,
        910,
        80,
        '<property id="2858"><data><unsignedByte>199</unsignedByte></data></property>'
        '<property id="1248"><data><array><struct>'
        '<structElement><BACoid id="2">789</BACoid></structElement>'
        '<structElement><struct><structElement><BACoid id="0">0</BACoid></structElement></struct></structElement>'
        "</struct></array></data></property>",
    )
    return bus + sensor + node(prefix + ".2_789", 165, 2, 789, "")


def test_cv_terminal_moves_leave_network_sensor_values_alone():
    sensor = mapped_sensor()
    src = fixture(cv_xml(sensor))
    assert CafHardwareBindings(src).summary()["supported"]
    for ref, old, new in (("8-1/3_20", 2, 3), ("8-1/1_50", 4, 5)):
        moved, _ = edit(src, ref, old, new)
        assert sensor.encode() in CafArchive(moved).xml


@pytest.mark.parametrize(
    "old, bad",
    [
        ('<BACoid id="2">789', '<BACoid id="3">20'),
        ('<BACoid id="2">789', '<BACoid id="2">790'),
        ("<unsignedByte>1</unsignedByte>", "<unsignedByte>0</unsignedByte>"),
        ('<property id="2858">', '<property id="519">'),
        ('classid="165"', 'classid="240"'),
        ('classid="910"', 'classid="0910"'),
    ],
)
def test_nested_sa_map_cannot_claim_a_local_terminal_or_unknown_owner(old, bad):
    sensor = mapped_sensor().replace(old, bad, 1)
    assert sensor != mapped_sensor()
    assert not CafHardwareBindings(fixture(cv_xml(sensor))).summary()["supported"]
