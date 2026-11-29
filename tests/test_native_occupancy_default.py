import struct
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from bacpypes3.apdu import ReadPropertyMultipleACK, SimpleAckPDU
from bacpypes3.basetypes import (
    ErrorType,
    ReadAccessResult,
    ReadAccessResultElement,
    ReadAccessResultElementChoice,
)
from bacpypes3.object import DeviceObject, MultiStateValueObject
from bacpypes3.pdu import Address
from bacpypes3.primitivedata import (
    Boolean,
    CharacterString,
    Enumerated,
    ObjectIdentifier,
    PropertyIdentifier,
)
from bms_tool import native_occupancy_default as occ
from bms_tool.mstp import header_crc

from .test_controller_application import encoded, native_record
from .test_moi_parameters import parameters_source


def files(*, duplicate=False, default=None, internal_input=False, base_files=None):
    base, directory, values = (
        base_files if base_files is not None else parameters_source(compressed=False)
    )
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


def saved(data, code):
    entry = struct.pack(">HIHBBHHH", 16, (524 << 22) | 17, 3111, 0x6F, 9, 524, len(data[12]), 0)
    raw = code.to_bytes(2, "big")
    return {3: data[3], 11: data[11] + entry, 12: data[12] + raw + bytes([header_crc(raw) ^ 255])}


def test_omitted_explicit_saved_and_restore():
    before = files()
    binding = occ.program_binding(before[3])
    assert binding["application_default"] == 0
    assert occ.program_binding(files(default=Enumerated(1))[3])["application_default"] == 1
    after = saved(before, 1)
    assert occ.verify_saved_change(before, after, binding, 1)["saved"] == "Unoccupied"
    recovery = saved(before, 0)
    assert occ.verify_saved_change(after, recovery, binding, 0)["saved"] == "Occupied"
    assert occ.saved_setting(recovery, binding)["code"] == 0


def test_internal_inputs_with_effective_occupancy_name_do_not_hide_the_output():
    assert occ.program_binding(files(internal_input=True)[3])["output"] == "multi-state-value,23"


@pytest.mark.parametrize(
    "override,timer,schedule,sensor,expected",
    [
        ("Standby", True, "Unoccupied", "Occupied", "Standby"),
        ("Not Set", True, "Unoccupied", "Not Set", "Bypass"),
        ("Bypass", False, "Unoccupied", "Not Set", "Unoccupied"),
        ("Not Set", False, "Occupied", "Unoccupied", "Standby"),
        ("Not Set", False, "Not Set", "Occupied", "Occupied"),
        ("Not Set", False, "Not Set", "Not Set", "Unoccupied"),
    ],
)
def test_effective_occupancy_uses_the_timer_output(override, timer, schedule, sensor, expected):
    assert (
        occ.effective_mode(
            {
                "override": override,
                "bypass_timer": timer,
                "schedule": schedule,
                "sensor": sensor,
                "bypass": "Inactive",
                "default": "Unoccupied",
            }
        )
        == expected
    )


@pytest.mark.parametrize("fault", [None, "firmware", "effective output", "input state", "quality"])
async def test_read_checks_both_occupancy_outputs_and_the_actual_timer(monkeypatch, fault):
    binding = occ.program_binding(files()[3])
    device, module, output = (binding[key] for key in ("device", "module", "output"))
    props = {
        device: {75: device, 120: 5, 77: binding["name"], 70: binding["model"], 44: "1.0"},
        module: {
            75: module,
            77: binding["reference"],
            3110: 0,
            3111: 1,
            3112: 4,
            50032: 2,
            50208: 3,
            50209: 2,
            3132: True,
        },
        output: {
            75: output,
            77: "EFF-OCC",
            81: False,
            103: 0,
            110: ["Occupied", "Unoccupied", "Bypass", "Standby"],
            85: 3,
        },
    }
    if fault == "firmware":
        props[device][44] = "2.0"
    elif fault == "effective output":
        props[output][85] = 2
    elif fault == "input state":
        props[module][50209] = 8
    elif fault == "quality":
        props[output][103] = 1

    async def read(session, budget, obj, prop, schema, **options):
        if obj == module and prop == 3132:
            assert schema.get_property_type(prop) is Boolean
        if obj == module and prop == 3111:
            assert schema.get_property_type(prop) is Enumerated
        return props[obj][prop], {"status": "ok"}

    monkeypatch.setattr(
        occ, "ApplicationWire", lambda _: SimpleNamespace(reader=SimpleNamespace(read=read))
    )
    observation = occ.observe(
        SimpleNamespace(timeout=1, request_gap=0), {"evidence_layer": True}, binding, "1.0"
    )
    if fault:
        with pytest.raises(ValueError):
            await observation
    else:
        observed = await observation
        assert observed["default"] == "Unoccupied" and observed["effective"] == "Bypass"
        assert observed["bypass_timer"] is True and observed["bypass"] == "Inactive"


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "unsupported",
        "one timeout",
        "wrong property",
        "wrong sender object",
        "wrong type",
        "denied",
    ],
)
async def test_grouped_source_checked_occupancy_reads(monkeypatch, fault):
    binding = occ.program_binding(files()[3])
    device, module, output = (binding[k] for k in ("device", "module", "output"))
    schema = {device: DeviceObject, module: occ._ModuleProperties, output: MultiStateValueObject}
    fields = {
        device: {75: device, 77: binding["name"], 70: binding["model"], 120: 5, 44: "1.0"},
        module: {
            75: module,
            77: binding["reference"],
            3111: 1,
            3110: 0,
            3112: 4,
            50032: 2,
            50208: 3,
            50209: 2,
            3132: True,
        },
        output: {
            75: output,
            77: "EFF-OCC",
            81: False,
            103: 0,
            110: ["Occupied", "Unoccupied", "Bypass", "Standby"],
            85: 3,
        },
    }
    batches, singles = [], []

    def typed(obj, prop):
        return schema[obj].get_property_type(PropertyIdentifier(prop))(fields[obj][prop])

    async def read(session, budget, obj, prop, actual_schema, **options):
        assert schema[obj] == actual_schema
        singles.append((obj, prop))
        return typed(obj, prop), {"status": "ok"}

    async def exchange(session, request, expected):
        assert expected is ReadPropertyMultipleACK
        (spec,) = request.listOfReadAccessSpecs
        obj = str(spec.objectIdentifier)
        batches.append(obj)
        if fault == "one timeout" and len(batches) == 1:
            raise TimeoutError()
        if fault == "unsupported":
            raise ValueError("Application File operation rejected: unrecognized-service")
        results = []
        for selector in spec.listOfPropertyReferences:
            prop = int(selector.propertyIdentifier)
            assert selector.propertyArrayIndex is None
            native = typed(obj, prop)
            result = ReadAccessResultElementChoice(propertyValue=native)
            if obj == module and prop == 3111:
                if fault == "wrong property":
                    prop = 3110
                if fault == "wrong type":
                    result = ReadAccessResultElementChoice(propertyValue=CharacterString("Unknown"))
                if fault == "denied":
                    result = ReadAccessResultElementChoice(
                        propertyAccessError=ErrorType(
                            errorClass="property", errorCode="read-access-denied"
                        )
                    )
            results.append(ReadAccessResultElement(propertyIdentifier=prop, readResult=result))
        identifier = "device,555" if fault == "wrong sender object" and obj == device else obj
        return ReadPropertyMultipleACK(
            listOfReadAccessResults=[
                ReadAccessResult(objectIdentifier=identifier, listOfResults=results)
            ]
        )

    monkeypatch.setattr(
        occ, "ApplicationWire", lambda _: SimpleNamespace(reader=SimpleNamespace(read=read))
    )
    sess = {"evidence_layer": True}
    call = occ.observe(
        SimpleNamespace(timeout=1, request_gap=0), sess, binding, "1.0", exchange=exchange
    )
    if fault not in (None, "unsupported", "one timeout"):
        with pytest.raises(ValueError):
            await call
        assert not singles
    else:
        observed = await call
        assert (
            observed["default"] == "Unoccupied"
            and observed["effective"] == "Bypass"
            and observed["bypass_timer"]
        )
        if fault == "one timeout":
            assert batches == [device, device, module, output] and not singles
            assert sess["occupancy_group_retries"] == ["timeout"]
        elif fault:
            assert batches == [device] and len(singles) == sum(len(row) for row in fields.values())
            assert sess["occupancy_read_fallbacks"]
        else:
            assert batches == [device, module, output] and not singles


@pytest.mark.parametrize("alias", ["offset", "selector", "unknown storage"])
def test_ambiguous_dynamic_storage_refused(alias):
    before = files()
    binding = occ.program_binding(before[3])
    data = saved(before, 1)
    oid = ((524 if alias == "offset" else 19) << 22) | 17
    other = struct.pack(
        ">HIHBBHHH",
        16,
        oid,
        85 if alias == "offset" else 3111,
        0xA0 if alias == "unknown storage" else 0x6F,
        9,
        524,
        len(before[12]),
        0,
    )
    data[11] += other
    with pytest.raises(ValueError):
        occ.saved_setting(data, binding)


@pytest.mark.parametrize(
    "bad", ["duplicate", "datatype", "crc", "directory", "other value", "base", "no persistence"]
)
def test_ambiguous_or_unrelated_edits_refused(bad):
    before = files()
    if bad in ("duplicate", "datatype"):
        with pytest.raises(ValueError):
            occ.program_binding(
                files(
                    duplicate=bad == "duplicate",
                    default=CharacterString("unknown") if bad == "datatype" else None,
                )[3]
            )
        return
    binding = occ.program_binding(before[3])
    after = saved(before, 1)
    if bad == "crc":
        after[12] = after[12][:-1] + bytes([after[12][-1] ^ 1])
    elif bad == "directory":
        after[11] = after[11][:-16] + after[11][-16:] + after[11][-16:]
    elif bad == "other value":
        after[12] = bytes([after[12][0] ^ 1]) + after[12][1:]
    elif bad == "base":
        after[3] += b"x"
    else:
        after = before
    with pytest.raises(ValueError):
        occ.verify_saved_change(before, after, binding, 1)


@pytest.mark.parametrize(
    "stale,requested,writes",
    [
        (False, "Unoccupied", 1),
        (True, "Unoccupied", 0),
        (False, "Standby", 0),
        (False, "Occupied", 0),
    ],
)
async def test_review_dispatches_only_the_module_enum_without_priority(
    monkeypatch, stale, requested, writes
):
    events = []
    binding = occ.program_binding(files()[3])
    review = {"default": "Occupied", "effective": "Occupied"}

    async def observe(*args, **kwargs):
        return {**review, "effective": "Unoccupied"} if stale else review.copy()

    class Wire:
        def __init__(self, path):
            pass

        @asynccontextmanager
        async def receive(self, session, request):
            yield {"response": {"checked": True}}

        def validate(self, reply, session, request, proof):
            assert reply.apduService == request.apduService

    async def exchange(app, request, *, single_attempt, response_timeout, before_send):
        assert single_attempt and response_timeout > 0
        assert (
            str(request.objectIdentifier) == binding["module"]
            and int(request.propertyIdentifier) == 3111
        )
        assert type(request.propertyValue.cast_out(Enumerated)) is Enumerated
        assert int(request.propertyValue.cast_out(Enumerated)) == 1
        assert request.priority is None and request.propertyArrayIndex is None
        before_send(request)
        events.append("sent")
        return SimpleAckPDU(service_choice=request.apduService)

    monkeypatch.setattr(occ, "observe", observe)
    monkeypatch.setattr(occ, "ApplicationWire", Wire)
    monkeypatch.setattr(occ, "confirmed_exchange", exchange)
    run = occ.write_reviewed(
        SimpleNamespace(),
        {"app": None, "target": Address("12:7")},
        binding,
        "test",
        review,
        requested,
        before_send=lambda packet: events.append("journal"),
    )
    if writes:
        assert (await run)["acknowledged"]
        assert events == ["journal", "sent"]
    else:
        with pytest.raises(ValueError):
            await run
        assert events == []
