"""Exercise only local inputs and parameter files, with synthetic terminal references."""

import json
import struct
import sys

import pytest
from bacpypes3.primitivedata import CharacterString, Enumerated, ObjectIdentifier, Unsigned
from bms_tool.__main__ import main
from bms_tool.moi_identity import MoiIdentity, sha
from bms_tool.moi_parameters import ParameterApplication
from bms_tool.mstp import header_crc
from bms_tool.native_inputs import (
    NativeInputCompiler,
    archive,
    encoded,
    native_record,
    raw_property,
    replace_properties,
)
from bms_tool.native_parallel_inputs import inspect_inputs
from bms_tool.native_parameter_qualification import qualify_parameter_additions

from .test_native_parallel_follower import MASTER, follower
from .test_native_parallel_reheat import local_reference, sample
from .test_native_parallel_speed import speed_source
from .test_native_parallel_zone import zone_source


def wired(files, *, missing=False, contact=None, version=62):
    """Give the logic fixtures direct physical input references and a network room sensor."""
    app = MoiIdentity(files[3])
    read = app.reader.scalar
    rows = []
    paths = {"DA-VP": "0_14", "DA-T": "0_15", "SF-S": "3_812"}
    for row in app.records:
        cid, name = row["class_id"], read(row, 2390)
        changes = {}
        if row is app.root:
            changes = {pid: encoded(Unsigned(version)) for pid in (4128, 4129)}
        elif cid in (240, 242):
            changes = {32527: encoded(CharacterString("controller/" + paths[name]))}
            if name == "DA-VP":
                changes.update({519: encoded(Unsigned(4)), 518: encoded(Enumerated(9))})
            if cid == 242:
                if missing:
                    continue
                changes.update(contact or {})
        elif cid == 556 and name in paths:
            original = {"DA-VP": "integral", "DA-T": "duct", "SF-S": "current"}[name]
            if raw_property(app, row, 3399) == local_reference("controller/" + original) + b"\x2f":
                changes[3399] = local_reference("controller/" + paths[name])
        rows.append(
            replace_properties(app, row, changes)
            if changes
            else app.data[row["offset"] : row["end_offset"]]
        )

    rows.append(
        native_record(
            628,
            854,
            [
                (32527, encoded(CharacterString("controller/room.0_854"))),
                (75, encoded(ObjectIdentifier((0, 854)))),
                (2390, encoded(CharacterString("Zone"))),
                (31, encoded(CharacterString("NetSensor"))),
            ],
        )
    )
    if version == 60:
        rows.append(
            native_record(612, 81, [(32527, encoded(CharacterString("controller/flow-test")))])
        )
    dynamic = bytearray(files[12])
    for slot in (0, 2):
        dynamic[slot : slot + 2] = bytes([version, header_crc(bytes([version])) ^ 255])
    return {**files, 3: archive(app, rows), 12: bytes(dynamic)}


@pytest.mark.parametrize(
    "builder, selection",
    [
        (sample, {}),
        (zone_source, {"zone_state": True}),
        (speed_source, {"variable_speed": True}),
        (follower, {"master_instance": MASTER}),
    ],
)
def test_local_assignment_and_wire_are_distinct_from_physical_proof(builder, selection):
    files = wired(builder())
    before = files.copy()
    res = inspect_inputs(files, **selection)
    assert files == before
    assert res["inputs_sha256"] == {str(k): sha(b) for k, b in before.items()}
    assert res["controller_name"] == MoiIdentity(files[3]).summary()["name"]
    assert (
        res["selection"]
        == {"variable_speed": False, "zone_state": False, "master_instance": None} | selection
    )
    assert res["fan_path_matches"] and res["fan_status_source"] == "binary-input,812"
    assert res["local_inputs"]["IN2"]["polarity"] is None
    assert res["local_inputs"]["integral"]["name"] == "DA-VP"
    assert res["unassigned_in_capture"] == ["IN3"]
    assert res["network_inputs"] == [
        {"object": "analog-input,854", "name": "Zone", "terminal": "NetSensor"}
    ]
    assert not res["limitations"]
    assert not res["physical_proof_verified"] and not res["production_transfer_qualified"]
    assert not res["controller_queries"] and res["writes"] == 0
    assert "review_sha256" not in res


def test_actual_assignment_instead_of_assumed_terminal():
    files = wired(speed_source(contact=1), contact={84: encoded(Enumerated(1))})
    res = inspect_inputs(files, variable_speed=True)
    assert res["local_inputs"]["IN1"]["polarity"] == "reverse"
    assert res["local_inputs"]["IN2"]["name"] == "DA-T"
    assert res["fan_path_matches"] and not res["physical_proof_verified"]


@pytest.mark.parametrize("version", [60, 62])
def test_named_logic_node_is_not_a_physical_contact(version):
    res = inspect_inputs(wired(zone_source(), missing=True, version=version), zone_state=True)
    assert res["unassigned_in_capture"] == ["IN2", "IN3"]
    assert not res["fan_path_matches"] and res["fan_status_source"] is None
    assert not res["current_input_candidates"]
    assert any("no local binary input" in text for text in res["limitations"])
    assert any("Format 60" in text for text in res["limitations"]) == (version == 60)


def test_contact_in_wrong_drawing_is_only_a_candidate():
    files = wired(zone_source(fault="sensor"))
    app = MoiIdentity(files[3])
    (sensor,) = (
        row
        for row in app.records
        if row["class_id"] == 556 and app.reader.scalar(row, 2390) == "SF-S"
    )
    assert raw_property(app, sensor, 3399) == local_reference("controller/relay") + b"\x2f"
    result = inspect_inputs(files, zone_state=True)
    assert result["current_input_candidates"] == ["binary-input,812"]
    assert result["limitations"] and not result["fan_path_matches"]
    assert result["fan_status_source"] is None


@pytest.mark.parametrize(
    "changes",
    [
        {519: Unsigned(1), 31: CharacterString("UI IN1")},
        {519: Unsigned(3)},
        {519: Enumerated(2)},
        {32527: CharacterString("controller/3_123")},
        {3645: Unsigned(1)},
        {84: Enumerated(2)},
        {75: ObjectIdentifier((3, 999))},
    ],
)
def test_ambiguous_or_remote_terminal_cannot_be_reported_free(changes):
    files = wired(sample(), contact={k: encoded(v) for k, v in changes.items()})
    with pytest.raises(ValueError):
        inspect_inputs(files)


def arguments(tmp_path, files):
    result = ["bms-tool", "parallel-reheat-draft", "--inspect-inputs", "--zone-state"]
    for flag, k in (("application", 3), ("static", 11), ("dynamic", 12)):
        path = tmp_path / flag
        path.write_bytes(files[k])
        result.extend(["--" + flag, str(path)])
    return result


def test_inspection_without_an_allocator_or_export(tmp_path, monkeypatch, capsys):
    files = wired(zone_source())
    args = arguments(tmp_path, files)
    before = {p: p.read_bytes() for p in tmp_path.iterdir()}
    monkeypatch.setattr(sys, "argv", args)
    main()
    assert json.loads(capsys.readouterr().out) == inspect_inputs(files, zone_state=True)
    assert {p: p.read_bytes() for p in tmp_path.iterdir()} == before
    args[-1] = args[-3]
    with pytest.raises(ValueError, match="distinct"):
        main()


@pytest.mark.parametrize(
    "extra",
    [
        ["--first-instance", "13000"],
        ["--purpose", "control"],
        ["--low-gain"],
        ["--early-taper"],
        ["--output", "do-not-save"],
        ["--review-sha256", "a" * 64],
    ],
)
def test_no_export_or_draft_options_during_inspection(extra, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", arguments(tmp_path, wired(sample())) + extra)
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2


def pair(context, flow, position):
    return bytes([context * 16 + 14, 0x44]) + struct.pack(
        ">fBfB", flow, 0x44, position, context * 16 + 15
    )


def static_row(pid, datatype, contents):
    group = b"\x1e" + contents + b"\x1f\x00\x00"
    body = struct.pack(">IHBBH", (612 << 22) | 81, pid, 0x4F, datatype, 612)
    return struct.pack(">H", len(body) + len(group) + 4) + body + group + b"\x00\x00"


def test_inspection_lists_history_and_keeps_it_out_of_application_edits():
    files = wired(zone_source(), version=60)
    before = inspect_inputs(files, zone_state=True)
    samples = pair(2, 18.75, 66) + pair(2, 3.0, 0)
    files[11] += static_row(3668, 8, b"\x82\x00\x80") + static_row(3669, 22, samples)
    preserved = files.copy()
    report = inspect_inputs(files, zone_state=True)
    assert preserved == files
    assert report["effective_sha256"] == before["effective_sha256"]
    assert report["inputs_sha256"]["11"] != before["inputs_sha256"]["11"]
    assert not report["fan_path_matches"] and report["current_input_candidates"]
    flags, result = report["historical_box_flow_results"]
    assert flags["value"] == [1, 0, 0, 0, 0, 0, 0, 0]
    assert result["encoded_sha256"] == sha(samples)
    assert result["value"] == [
        {"flow": 18.75, "damper_position_percent": 66.0},
        {"flow": 3.0, "damper_position_percent": 0.0},
    ]
    with pytest.raises(ValueError, match="Unsupported inline"):
        NativeInputCompiler(files)
    saved = ParameterApplication(files[3], files[11], files[12], read_box_flow=True)
    with pytest.raises(ValueError, match="historical"):
        saved.compile()
    with pytest.raises(ValueError, match="historical"):
        saved.compile(inspection_only=1)
    image, evidence = saved.compile(inspection_only=True)
    with pytest.raises(ValueError, match="preservation"):
        qualify_parameter_additions(image, evidence)


@pytest.mark.parametrize(
    "version, prop, kind, raw",
    [
        (62, 3669, 22, pair(2, 1, 1)),
        (60, 3669, 8, b"\x82\x00\x80"),
        (60, 3668, 22, pair(2, 1, 1)),
        (60, 3668, 8, b"\x82\x01\x00"),
        (60, 3669, 22, pair(4, 10, 5)),
        (60, 3669, 22, pair(2, float("nan"), 5)),
        (60, 3669, 22, b"\x2e\x44\x00\x00\x00\x00\x2f"),
    ],
)
def test_invalid_historical_values_do_not_produce_inspections(version, prop, kind, raw):
    files = wired(sample(), version=version)
    files[11] += static_row(prop, kind, raw)
    with pytest.raises(ValueError):
        inspect_inputs(files)


def test_incomplete_files_or_profile_conflicts_cannot_produce_a_report():
    files = wired(sample())
    with pytest.raises(ValueError, match="both saved"):
        inspect_inputs({3: files[3]})
    with pytest.raises(ValueError, match="one parallel"):
        inspect_inputs(files, variable_speed=True, zone_state=True)
    with pytest.raises(ValueError, match="distinct"):
        inspect_inputs(files, master_instance=MoiIdentity(files[3]).instance)
    corrupt = bytearray(files[12])
    corrupt[1] ^= 1
    with pytest.raises(ValueError, match="checksum"):
        inspect_inputs({**files, 12: bytes(corrupt)})
