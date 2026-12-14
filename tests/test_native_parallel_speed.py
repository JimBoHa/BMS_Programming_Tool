"""Synthetic speed-controller application with a delayed selector and independent contact."""

import json
import sys
from itertools import product

import pytest
from bacpypes3.primitivedata import CharacterString, Enumerated, ObjectIdentifier, Real, Unsigned
from bms_tool.__main__ import main
from bms_tool.moi_application import _structs
from bms_tool.moi_identity import MoiIdentity
from bms_tool.native_inline_monitor import atoms, record
from bms_tool.native_inline_primitives import catalogue
from bms_tool.native_inputs import archive, encoded, raw_property, replace_properties
from bms_tool.native_parallel_reheat import topology
from bms_tool.native_parallel_sequence import VariableSpeedSequence, compare_pair, compile_parallel

from .test_native_parallel_reheat import FIRST, fan_permit, local_reference, sample


def speed_source(model="MS-VMA1630-0", *, contact=2, fault=None):
    files = sample(model, contact=contact, miswire=fault == "contact")
    app = MoiIdentity(files[3])
    read = app.reader.scalar
    (root,) = (r for r in app.records if r["class_id"] == 575)
    ref = read(root, 32527)
    held, loop, output = (f"{ref}.{path}" for path in ("538_816", "536_817", "555_813"))
    speed = "controller/speed"
    inputs = [(538, 816), (536, 817)]
    order = [12, 8, 0, 1, 2, 3, 4, 5, 13, 9, 10, 6, 7, 11]
    if fault == "order":
        order[0], order[8] = order[8], order[0]

    def wires(edges):
        return b"".join(b"\x3e" + atoms(Unsigned, e) + b"\x3f" for e in edges)

    edges = [
        tuple(map(int, row)) for row in _structs(root["properties"][3118]["tags"], (Unsigned,) * 4)
    ]
    edges.remove((10, 85, 11, 7000))
    edges.extend([(10, 85, 12, 513), (12, 85, 13, 7003), (13, 8000, 11, 7000)])
    if fault == "feedback":
        edges.append((10, 85, 8, 513))
    if fault == "bypass":
        edges[-1] = (6, 800, 11, 7000)
    if fault == "duplicate":
        edges.append((6, 800, 11, 7000))
    if fault == "held":
        edges[-2] = (10, 85, 13, 7003)
    fields = {
        3375: raw_property(app, root, 3375)[:-1] + atoms(ObjectIdentifier, inputs),
        3117: atoms(Unsigned, order),
        3118: wires(edges),
    }
    rows = []

    def add(cid, number, typ, path, props):
        fields = {k: v if isinstance(v, bytes) else encoded(v) for k, v in props.items()}
        rows.append(record(cid, number, typ, path, fields))

    for row in app.records:
        path = read(row, 32527)
        if row is root:
            rows.append(replace_properties(app, row, fields))
        elif row["class_id"] == 240 and read(row, 2390) == "DA-T":
            pin = contact if fault == "shared" else 3 - contact
            rows.append(
                replace_properties(
                    app,
                    row,
                    {519: encoded(Unsigned(pin)), 31: encoded(CharacterString(f"UI IN{pin}"))},
                )
            )
        elif path == "controller/relay":
            add(
                241,
                813,
                1,
                speed,
                {
                    2390: CharacterString("SF-O"),
                    31: CharacterString("CO OUT5"),
                    990: Unsigned(4 if fault == "terminal" else 5),
                    117: Enumerated(64 if fault == "units" else 98),
                    661: Enumerated(0 if fault == "mode" else 5),
                    652: Real(12.5),
                },
            )
        elif path == output:
            add(
                555,
                813,
                555,
                output,
                {
                    2390: CharacterString("SF-O"),
                    3670: Enumerated(694),
                    3672: local_reference(speed, 81 if fault == "property" else 85),
                },
            )
        elif path == f"{output}.19_904":
            add(
                526,
                904,
                2,
                f"{output}.2_904",
                {
                    3365: Enumerated(7000),
                    117: Enumerated(98),
                    3113: Real(100 if fault == "default" else 0),
                },
            )
        else:
            rows.append(app.data[row["offset"] : row["end_offset"]])
    add(538, 816, 538, held, {3670: Enumerated(80)})
    for cid, n, pin in ((528, 943, 513), (529, 944, 85)):
        add(
            cid,
            n,
            19,
            f"{held}.19_{n}",
            {
                3365: Enumerated(pin),
                74: Unsigned(3 if fault == "states" else 2),
                931: Enumerated(647),
                3113: Enumerated(0),
            },
        )
    add(
        536,
        817,
        536,
        loop,
        {
            2390: CharacterString("Heating Fan PID"),
            3670: Enumerated(0),
            3375: atoms(ObjectIdentifier, [(528, 945), (252, 947), (527, 946)]),
            3117: atoms(Unsigned, [0, 1, 2]),
            3118: wires([(1, 85, 2, 513)]),
        },
    )
    add(
        528,
        945,
        19,
        f"{loop}.19_945",
        {
            3365: Enumerated(7003),
            2390: CharacterString("SF-C"),
            74: Unsigned(2),
            3670: Enumerated(231),
        },
    )
    add(252, 947, 252, f"{loop}.252_947", {3670: Enumerated(20)})
    add(
        527,
        946,
        2,
        f"{loop}.2_946",
        {
            3365: Enumerated(8000),
            2390: CharacterString("HTG FAN O"),
            3670: Enumerated(233),
        },
    )
    return {**files, 3: archive(app, rows)}


@pytest.mark.parametrize(
    "fault",
    [
        "contact",
        "order",
        "feedback",
        "bypass",
        "duplicate",
        "held",
        "shared",
        "terminal",
        "units",
        "mode",
        "property",
        "default",
        "states",
    ],
)
def test_speed_path_rejects_unverified_wiring_or_types(fault):
    app = MoiIdentity(speed_source(fault=fault)[3])
    assert not app.reader.errors
    (root,) = (r for r in app.records if r["class_id"] == 575)
    graph = app.reader.diagram(app.reader.scalar(root, 32527), retained_activity_refs=True)
    with pytest.raises(ValueError):
        topology(app, graph, variable_speed=True)


@pytest.mark.parametrize("model,contact", [("MS-VMA1630-0", 1), ("FX-PCV1630-0", 2)])
def test_only_the_valve_changes_and_speed_control_is_preserved(model, contact):
    files = speed_source(model, contact=contact)
    obs, report = compile_parallel(files, FIRST, purpose="observe", variable_speed=True)
    ctl, review = compile_parallel(files, FIRST, purpose="control", variable_speed=True)
    check = compare_pair(files, obs, ctl, variable_speed=True)
    assert check["destination"] == "HTG-O" and check["changed_connections"] == 1
    assert check["fan_wiring_unchanged"]
    for item in (report, review):
        assert item["profile"] == "native-variable-speed-reheat-draft/1"
        assert item["fan_terminals"] == {
            "fan_command": "CO OUT5",
            "fan_status": f"UI IN{contact}",
            "duct": f"UI IN{3 - contact}",
        }
        assert item["fan_signals"] == {
            "fan_request": [10, 85],
            "fan_proof": [8, 8000],
            "previous_request": [12, 85],
            "fan_speed": [13, 8000],
        }
        assert not item["controller_queries"] and not item["physical_proof_verified"]
        assert not item["production_transfer_qualified"]
        comp = item["compilation"]
        assert not comp["field_execution_verified"]
        assert comp["activity_layout"]["flattened_schedule_verified"]
        assert comp["old_wires_replaced"] == int(item is review)
        assert comp["new_avs"]["MAX-DA-T"]["default"] == 125
        assert comp["new_avs"]["VLV-LOCKOUT-CFM"]["default"] == 30
    initial = MoiIdentity(files[3])
    for data in (obs, ctl):
        active = MoiIdentity(data)
        assert not active.reader.errors
        for name, row in initial.reader.records.items():
            if name == "controller/speed" or ".536_817" in name or ".538_816" in name:
                assert row["sha256"] == active.reader.records[name]["sha256"]
    with pytest.raises(ValueError):
        compare_pair(files, obs, ctl)


def test_variable_speed_requires_explicit_profile_and_cannot_select_a_relay():
    for source, enabled in ((sample(), True), (speed_source(), False), (speed_source(), 1)):
        with pytest.raises(ValueError):
            compile_parallel(source, FIRST, purpose="observe", variable_speed=enabled)


def test_request_edges_drive_and_contact_must_agree_even_with_primary_air():
    files = speed_source()
    compiler = VariableSpeedSequence(files, catalogue(files[3]), FIRST)
    names, evaluate = fan_permit(compiler)

    def permit(now, held, speed, proof, primary, *, ready=True, thermal=True, cmd=False, bi=False):
        return evaluate(
            {
                compiler.fan_signals["fan_request"]: now,
                compiler.fan_signals["previous_request"]: held,
                compiler.fan_signals["fan_speed"]: speed,
                compiler.fan_signals["fan_proof"]: proof,
                (names["Inline proven average airflow"], 85): primary,
                (names["Inline complete timed history"], 85): ready,
                (names["Inline valid discharge permit"], 85): thermal,
                (names["Fan request out of service"], 8000): cmd,
                (names["Fan status out of service"], 8000): bi,
            }
        )

    states = [0, 1, 2, None]
    speeds = [None, -1, 0, 0.1, 100, 101, float("nan"), float("inf")]
    for now, held, speed, proof, primary in product(states, states, speeds, states, [True, False]):
        valid = now in (0, 1) and held in (0, 1) and speed is not None and 0 <= speed <= 100
        allow = valid and (proof == 1 if now or held or speed else proof == 0 and primary)
        assert permit(now, held, speed, proof, primary) is allow
    for state in ((1, 0, 0, 1, False), (0, 0, 0, 0, True)):
        assert permit(*state)
        for key in ("cmd", "bi"):
            for value in (True, None):
                assert not permit(*state, **{key: value})
        assert not permit(*state, ready=False)
        assert not permit(*state, thermal=False)


def test_variable_speed_save_requires_matching_local_review(tmp_path, monkeypatch, capsys):
    files = speed_source()
    argv = ["bms-tool", "parallel-reheat-draft", "--variable-speed", "--first-instance", str(FIRST)]
    for name, num in (("application", 3), ("static", 11), ("dynamic", 12)):
        path = tmp_path / name
        path.write_bytes(files[num])
        argv += ["--" + name, str(path)]
    monkeypatch.setattr(sys, "argv", argv)
    main()
    review = json.loads(capsys.readouterr().out)
    assert review["purpose"] == "observe" and not review["local_copy_written"]
    assert review["profile"] == "native-variable-speed-reheat-draft/1"
    active = [*argv, "--purpose", "control", "--low-gain"]
    out = tmp_path / "draft.moi"
    output = ["--output", str(out), "--review-sha256"]
    monkeypatch.setattr(sys, "argv", [*active, *output, review["review_sha256"]])
    with pytest.raises(ValueError, match="Review"):
        main()
    assert not out.exists()
    monkeypatch.setattr(sys, "argv", active)
    main()
    control = json.loads(capsys.readouterr().out)
    assert control["valve_connection"]["fan_wiring_unchanged"]
    assert control["valve_connection"]["changed_connections"] == 1
    monkeypatch.setattr(sys, "argv", [*active, *output, control["review_sha256"]])
    main()
    assert json.loads(capsys.readouterr().out)["local_copy_written"]
    assert not MoiIdentity(out.read_bytes()).reader.errors
    with pytest.raises(FileExistsError):
        main()


def test_speed_drawings_cannot_enter_existing_controller_workflow():
    from argparse import Namespace

    from bms_tool.native_inline_draft import reviewed_draft

    choices = Namespace(
        parallel_fan=True,
        variable_speed=True,
        first_instance=FIRST,
        layout="ordered-activities",
        sampling="alternating-pulses",
    )
    with pytest.raises(ValueError, match="SF-C"):
        reviewed_draft(speed_source(), choices, "observe")
