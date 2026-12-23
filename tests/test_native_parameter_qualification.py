"""Unknown omitted fields stay local until their application datatype is qualified."""

import struct

import pytest
from bacpypes3.primitivedata import (
    Boolean,
    CharacterString,
    Enumerated,
    ObjectIdentifier,
    Real,
    Unsigned,
)
from bms_tool.moi_parameters import ParameterApplication
from bms_tool.mstp import header_crc
from bms_tool.native_parameter_qualification import qualify_parameter_additions

from .test_controller_application import encoded, native_record
from .test_moi_parameters import binary_saved_state, parameters_source
from .test_native_applications import native_link as native_link  # noqa: F401


def moved_property(pid, *, slot=0, cid=470):
    archive, static, dynamic = parameters_source(cid=cid)
    static = bytearray(static)
    static[slot * 16 + 6 : slot * 16 + 8] = pid.to_bytes(2, "big")
    return archive, bytes(static), dynamic


def test_storage_valid_unknown_omitted_property_is_not_transfer_qualification():
    files = moved_property(65002)
    output, report = ParameterApplication(*files).compile()
    assert any(p.get("added") for p in report["changed_parameters"])
    with pytest.raises(ValueError, match="Unqualified omitted application property"):
        qualify_parameter_additions(output, report)


@pytest.mark.parametrize("cid", [194, 470, 777])
def test_root_application_type_is_qualified_without_a_model_inventory(cid):
    output, report = ParameterApplication(*moved_property(119, slot=4, cid=cid)).compile()
    qualification = qualify_parameter_additions(output, report)
    assert qualification["qualified_fields"] == 1
    assert qualification["model_inventory_used"] is False


def test_known_attribute_with_wrong_storage_derived_application_type_is_rejected():
    output, report = ParameterApplication(*moved_property(119)).compile()
    with pytest.raises(ValueError, match="qualified application datatype"):
        qualify_parameter_additions(output, report)


@pytest.mark.parametrize(
    "pid,value,accepted",
    [
        (813, Unsigned(1), True),
        (813, Unsigned(255), True),
        (813, Unsigned(256), False),
        (813, Enumerated(1), False),
        (3164, Real(900), True),
        (3164, Unsigned(900), False),
    ],
)
def test_saved_analog_input_defaults_require_their_actual_application_types(pid, value, accepted):
    root, _, _ = parameters_source(compressed=False)
    record = native_record(
        240, 101, [(32527, encoded(CharacterString("controller/input"))), (pid, encoded(value))]
    )
    data = bytearray(root)
    struct.pack_into("<I", data, 10, struct.unpack_from("<I", data, 10)[0] + 1)
    data.extend(struct.pack("<H", len(record) + 2) + record)
    report = {
        "changed_parameters": [{"class": 240, "instance": 101, "property": pid, "added": True}]
    }
    if accepted:
        assert qualify_parameter_additions(bytes(data), report)["qualified_fields"] == 1
    else:
        with pytest.raises(ValueError, match="qualified application datatype"):
            qualify_parameter_additions(bytes(data), report)


def single_saved_field(versions, cid, pid, value, *, extra=()):
    root = native_record(
        194,
        5136,
        [
            (32527, encoded(CharacterString("controller"))),
            (75, encoded(ObjectIdentifier((8, 5136)))),
            (2390, encoded(CharacterString("Authored controller"))),
            (70, encoded(CharacterString("UNLISTED-MODEL"))),
            (4128, encoded(Unsigned(versions[0]))),
            (4129, encoded(Unsigned(versions[1]))),
        ],
    )
    ai = native_record(
        cid,
        101,
        [(32527, encoded(CharacterString("controller/input"))), (pid, encoded(value)), *extra],
    )
    application = struct.pack("<6sHHI", b"\x02\x00MOI\x00", 194, 1, 2)
    application += b"".join(struct.pack("<H", len(r) + 2) + r for r in (root, ai))
    report = {
        "changed_parameters": [{"class": cid, "instance": 101, "property": pid, "added": True}]
    }
    return application, report


@pytest.mark.parametrize("versions", [(60, 60), (62, 62), (66, 65), (66, 66), (102, 102), (60, 62)])
@pytest.mark.parametrize("pid,value", [(813, Unsigned(1)), (3164, Real(900))])
def test_saved_analog_defaults_do_not_qualify_an_undeclared_data_model(versions, pid, value):
    application, report = single_saved_field(versions, 240, pid, value)
    if versions in {(60, 60), (62, 62), (66, 65)}:
        assert qualify_parameter_additions(application, report)["qualified_fields"] == 1
    else:
        with pytest.raises(ValueError, match="Unqualified omitted application property"):
            qualify_parameter_additions(application, report)


@pytest.mark.parametrize(
    "versions,cid,pid,value,wrong",
    [
        ((66, 65), 910, 518, Boolean(True), Enumerated(1)),
        ((67, 65), 910, 518, Boolean(False), Unsigned(0)),
        ((66, 65), 628, 1302, Boolean(False), Unsigned(0)),
        ((62, 62), 241, 652, Real(0), Unsigned(0)),
        ((62, 62), 526, 3113, Real(21), Unsigned(21)),
        ((62, 62), 251, 84, Enumerated(1), Enumerated(2)),
        ((62, 62), 251, 84, Enumerated(0), Unsigned(0)),
        ((60, 60), 241, 652, Real(1), Unsigned(1)),
        ((60, 60), 241, 653, Real(1), Unsigned(1)),
        *[
            pytest.param(
                (60, 60),
                cid,
                28,
                CharacterString("Example"),
                Unsigned(1),
                id=f"60-description-{cid}",
            )
            for cid in (526, 527, 528, 530)
        ],
        *[
            pytest.param(
                (62, 62),
                cid,
                28,
                CharacterString("Example"),
                Unsigned(1),
                id=f"legacy-description-{cid}",
            )
            for cid in (526, 527, 529, 530)
        ],
    ],
)
def test_saved_release_fields_use_explicit_application_datatypes(versions, cid, pid, value, wrong):
    assert (
        qualify_parameter_additions(*single_saved_field(versions, cid, pid, value))[
            "qualified_fields"
        ]
        == 1
    )
    with pytest.raises(ValueError, match="qualified application datatype|actuator polarity"):
        qualify_parameter_additions(*single_saved_field(versions, cid, pid, wrong))
    # A bare flag without a typed device identity and address must still fail on 68/65.
    unsupported = [(67, 66), (68, 65)] if (cid, pid) == (910, 518) else [(67, 65)]
    for pair in unsupported:
        with pytest.raises(ValueError, match="Unqualified omitted"):
            qualify_parameter_additions(*single_saved_field(pair, cid, pid, value))


@pytest.mark.parametrize("external,cid", [(3, 242), (4, 239), (5, 168)])
def test_counter_defaults_are_qualified_but_runtime_timestamps_are_not_injected(external, cid):
    output, report = ParameterApplication(*binary_saved_state(external=external, cid=cid)).compile()
    assert qualify_parameter_additions(output, report)["qualified_fields"] == 2
    assert len(report["retained_runtime_parameters"]) == 1


def actuator_parameters(acs, dmcs):
    root = native_record(
        194,
        5136,
        [
            (32527, encoded(CharacterString("controller"))),
            (75, encoded(ObjectIdentifier((8, 5136)))),
            (2390, encoded(CharacterString("Authored controller"))),
            (70, encoded(CharacterString("UNLISTED-MODEL"))),
            (4128, encoded(Unsigned(acs))),
            (4129, encoded(Unsigned(dmcs))),
        ],
    )
    actuator = native_record(
        251,
        2131,
        [(32527, encoded(CharacterString("controller/actuator")))],
    )
    archive = struct.pack("<6sHHI", b"\x02\x00MOI\x00", 194, 1, 2)
    archive += b"".join(struct.pack("<H", len(r) + 2) + r for r in (root, actuator))
    payload = (123456).to_bytes(4, "big")
    selector = ((1 << 22) | 2131).to_bytes(4, "big")
    body = selector + (978).to_bytes(2, "big") + b"\x6f\x02\x00\xfb\x00\x00\x12\x34"
    static = (len(body) + 2).to_bytes(2, "big") + body
    return archive, static, payload + bytes([header_crc(payload) ^ 255])


@pytest.mark.parametrize("acs,dmcs", [(60, 60), (62, 62), (102, 102), (60, 62)])
def test_legacy_actuator_application_field_is_limited_to_its_qualified_data_model(acs, dmcs):
    output, report = ParameterApplication(*actuator_parameters(acs, dmcs)).compile()
    if (acs, dmcs) == (60, 60):
        assert qualify_parameter_additions(output, report)["qualified_fields"] == 1
    else:
        with pytest.raises(ValueError, match="Unqualified omitted application property"):
            qualify_parameter_additions(output, report)


async def test_capture_and_preview_both_block_an_unqualified_field_before_any_restore(native_link):
    peer, _, _, service, target = native_link
    peer.files = dict(zip((3, 11, 12), moved_property(65002), strict=True))
    capture = await service.capture(**target, operation_id="unqualified-source-capture")
    assert capture["source_identity_matches"] and not capture["instance_edit_supported"]
    assert "Unqualified omitted" in capture["compiler_error"]
    with pytest.raises(ValueError, match="Unqualified omitted"):
        await service.preview(
            **target,
            operation_id="unqualified-field-review",
            capture_id=capture["id"],
            new_instance=5336,
        )
    assert not any(e[0] == "write" or (e[0] == "state" and "restore" in e[1]) for e in peer.events)
    assert not service.storage.receipts()


@pytest.mark.parametrize("acs", [67, 68])
@pytest.mark.parametrize(
    "fault",
    [
        "",
        "wrong-format",
        "wrong-dmcs",
        "next-release",
        "format-change",
        "domain",
        "unsigned",
        "range",
        "labels",
        "states",
        "count",
        "wrong-object",
        "missing-state-text",
        "domain-type",
        "duplicate-count",
    ],
)
def test_saved_occupancy_msv_needs_declared_domain_and_typed_native_value(acs, fault):
    labels = ["Occupied", "Unoccupied", "Bypass", "Standby"]
    if fault == "labels":
        labels.reverse()
    if fault == "states":
        labels.pop()
    props = [
        (75, encoded(ObjectIdentifier((19, 100 if fault == "wrong-object" else 101)))),
        (
            931,
            encoded(
                Unsigned(345)
                if fault == "domain-type"
                else Enumerated(102 if fault == "domain" else 345)
            ),
        ),
    ]
    if fault != "missing-state-text":
        props.append((110, b"".join(encoded(CharacterString(s)) for s in labels)))
    if fault == "count":
        props.append((74, encoded(Unsigned(3))))
    value = Unsigned(1) if fault == "unsigned" else Enumerated(4 if fault == "range" else 1)
    versions = {
        "wrong-format": (66, 65),
        "wrong-dmcs": (acs, 66),
        "next-release": (69, 65),
    }.get(fault, (acs, 65))
    image, report = single_saved_field(versions, 141, 104, value, extra=props)
    if fault == "format-change":
        report["changed_parameters"].append({"class": 194, "instance": 5136, "property": 4128})
    if fault == "duplicate-count":
        image, report = single_saved_field(
            (acs, 65),
            141,
            104,
            Enumerated(1),
            extra=[*props, (74, encoded(Unsigned(4)) + encoded(Unsigned(4)))],
        )
    if fault:
        with pytest.raises(
            ValueError, match="omitted application property|four-state native occupancy"
        ):
            qualify_parameter_additions(image, report)
    else:
        assert qualify_parameter_additions(image, report)["qualified_fields"] == 1


@pytest.mark.parametrize("selection", range(4))
def test_acs68_occupancy_replays_each_native_selection_with_explicit_count(selection):
    props = [
        (75, encoded(ObjectIdentifier((19, 101)))),
        (931, encoded(Enumerated(345))),
        (74, encoded(Unsigned(4))),
        (
            110,
            b"".join(
                encoded(CharacterString(s)) for s in ("Occupied", "UnOccupied", "Bypass", "Standby")
            ),
        ),
    ]
    image, report = single_saved_field((68, 65), 141, 104, Enumerated(selection), extra=props)
    assert qualify_parameter_additions(image, report)["qualified_fields"] == 1


@pytest.mark.parametrize("fault", ["", "type", "id", "format", "format-change"])
def test_saved_expansion_setting_is_tied_to_the_original_object(fault):
    image, report = single_saved_field(
        (66 if fault == "format" else 67, 65),
        598,
        3590,
        Enumerated(4) if fault == "type" else Unsigned(1234),
        extra=[(75, encoded(ObjectIdentifier((598, 102 if fault == "id" else 101))))],
    )
    if fault == "format-change":
        report["changed_parameters"].append({"class": 194, "instance": 5136, "property": 4129})
    if fault:
        with pytest.raises(
            ValueError,
            match="omitted application property|typed expansion object|qualified application datatype",
        ):
            qualify_parameter_additions(image, report)
    else:
        assert qualify_parameter_additions(image, report)["qualified_fields"] == 1


@pytest.mark.parametrize(
    "versions,oid,address,value,changed",
    [
        ((68, 65), 102, Unsigned(201), Boolean(True), False),
        ((68, 65), 101, Enumerated(201), Boolean(True), False),
        ((68, 65), 101, Unsigned(256), Boolean(True), False),
        ((68, 65), 101, Unsigned(201), Unsigned(1), False),
        ((68, 65), 101, Unsigned(201), Boolean(True), True),
        ((68, 66), 101, Unsigned(201), Boolean(True), False),
        ((69, 65), 101, Unsigned(201), Boolean(True), False),
    ],
)
def test_acs68_sensor_requires_original_format_address_identity_and_type(
    versions, oid, address, value, changed
):
    data, report = single_saved_field(
        versions,
        910,
        518,
        value,
        extra=[(75, encoded(ObjectIdentifier((910, oid)))), (2858, encoded(address))],
    )
    if changed:
        report["changed_parameters"].append({"class": 194, "instance": 5136, "property": 4128})
    with pytest.raises(
        ValueError, match="Unqualified omitted|SA device|qualified application datatype"
    ):
        qualify_parameter_additions(data, report)


@pytest.mark.parametrize("prop", [75, 2858])
def test_acs68_saved_slots_cannot_supply_the_sensor_identity(prop):
    data, report = single_saved_field(
        (68, 65),
        910,
        518,
        Boolean(True),
        extra=[(75, encoded(ObjectIdentifier((910, 101)))), (2858, encoded(Unsigned(202)))],
    )
    report["changed_parameters"].append({"class": 910, "instance": 101, "property": prop})
    with pytest.raises(ValueError, match="original format"):
        qualify_parameter_additions(data, report)


def test_acs68_does_not_accept_text_in_place_of_a_device_identifier():
    data, report = single_saved_field(
        (68, 65),
        910,
        518,
        Boolean(True),
        extra=[(75, encoded(CharacterString("910,101"))), (2858, encoded(Unsigned(202)))],
    )
    with pytest.raises(ValueError, match="original format"):
        qualify_parameter_additions(data, report)


@pytest.mark.parametrize("value", [Enumerated(0), Enumerated(1)])
def test_saved_cv_position_adjust_polarity_requires_original_analog_output(value):
    extra = [(75, encoded(ObjectIdentifier((1, 101))))]
    application, report = single_saved_field((66, 65), 251, 84, value, extra=extra)
    assert qualify_parameter_additions(application, report)["qualified_fields"] == 1
    for wrong in (Enumerated(2), Boolean(True), Unsigned(1)):
        with pytest.raises(ValueError, match="actuator polarity"):
            qualify_parameter_additions(*single_saved_field((66, 65), 251, 84, wrong, extra=extra))
    for oid in (None, (1, 102), (4, 101)):
        context = [] if oid is None else [(75, encoded(ObjectIdentifier(oid)))]
        with pytest.raises(ValueError, match="original analog output"):
            qualify_parameter_additions(
                *single_saved_field((66, 65), 251, 84, value, extra=context)
            )
    for version in ((66, 66), (67, 65), (68, 65)):
        with pytest.raises(ValueError, match="Unqualified omitted"):
            qualify_parameter_additions(*single_saved_field(version, 251, 84, value, extra=extra))
    report["changed_parameters"].append({"class": 194, "instance": 5136, "property": 4128})
    with pytest.raises(ValueError, match="original analog output"):
        qualify_parameter_additions(application, report)


@pytest.mark.parametrize("pid", [652, 653])
@pytest.mark.parametrize("value", [0.0, 25.5, 100.0])
def test_saved_analog_output_scaling_uses_real_percent(pid, value):
    app, report = single_saved_field(
        (68, 65), 241, pid, Real(value), extra=[(75, encoded(ObjectIdentifier((1, 101))))]
    )
    assert qualify_parameter_additions(app, report)["qualified_fields"] == 1


@pytest.mark.parametrize("pid", [652, 653])
@pytest.mark.parametrize(
    "versions,identifier,value,changed",
    [
        ((67, 65), (1, 101), Real(20), None),
        ((68, 66), (1, 101), Real(20), None),
        ((68, 65), (0, 101), Real(20), None),
        ((68, 65), (1, 102), Real(20), None),
        ((68, 65), None, Real(20), None),
        ((68, 65), (1, 101), Unsigned(20), None),
        ((68, 65), (1, 101), Real(-0.1), None),
        ((68, 65), (1, 101), Real(101), None),
        ((68, 65), (1, 101), Real(float("inf")), None),
        ((68, 65), (1, 101), Real(20), (194, 5136, 4128)),
        ((68, 65), (1, 101), Real(20), (194, 5136, 4129)),
        ((68, 65), (1, 101), Real(20), (241, 101, 75)),
    ],
)
def test_analog_output_scaling_requires_original_target_and_valid_percent(
    pid, versions, identifier, value, changed
):
    extra = [(75, encoded(ObjectIdentifier(identifier)))] if identifier else []
    app, report = single_saved_field(versions, 241, pid, value, extra=extra)
    if changed:
        cid, instance, field = changed
        report["changed_parameters"].append({"class": cid, "instance": instance, "property": field})
    with pytest.raises(ValueError, match="Unqualified omitted|analog output|Real percentage"):
        qualify_parameter_additions(app, report)
