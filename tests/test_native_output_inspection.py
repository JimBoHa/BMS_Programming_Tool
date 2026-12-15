"""Local, independent, typed settings fixtures. No live connection or controller storage."""

import json
import struct
import sys

import pytest
from bacpypes3.primitivedata import (
    BitString,
    CharacterString,
    Enumerated,
    ObjectIdentifier,
    Real,
    Unsigned,
)
from bms_tool.__main__ import main
from bms_tool.application_store import PROFILE, evidence
from bms_tool.application_store import encoded as json_bytes
from bms_tool.moi_identity import sha
from bms_tool.mstp import header_crc
from bms_tool.native_output_inspection import inspect_outputs
from bms_tool.native_snapshot_restore import merged

from .pair_inputs import mask_row
from .pair_inputs import sample as paired_output
from .test_controller_application import encoded, native_record
from .test_moi_parameters import parameters_source
from .test_native_parallel_inputs import pair, static_row, wired, zone_source
from .test_native_runtime_io import identity, source
from .test_saved_command_restore_mask import fixture


def actuator(*, low=20, high=100, after=25, external=1, replace=None):
    base, directory, dynamic = parameters_source(compressed=False)
    props = {
        75: ObjectIdentifier((external, 31)),
        2390: CharacterString("Valve demand"),
        31: CharacterString("CO OUT4"),
        117: Enumerated(98),
        990: Unsigned(4),
        3478: Real(85),
        652: Real(low),
    }
    if high is not None:
        props[653] = Real(high)
    props.update(replace or {})
    row = native_record(241, 31, [(k, encoded(v)) for k, v in props.items()])
    app = bytearray(base)
    struct.pack_into("<I", app, 10, struct.unpack_from("<I", app, 10)[0] + 1)
    app.extend(struct.pack("<H", len(row) + 2) + row)
    if after is not None:
        value = struct.pack(">f", after)
        directory += struct.pack(
            ">HIHBBHHH", 16, (1 << 22) | 31, 652, 0x6F, 4, 241, len(dynamic), 0
        )
        dynamic += value + bytes([header_crc(value) ^ 255])
    return {3: bytes(app), 11: directory, 12: dynamic}


def manifest(files, ident):
    return json_bytes(
        evidence(
            {
                "profile": PROFILE,
                "identity": ident,
                "files": {str(k): {"bytes": len(v), "sha256": sha(v)} for k, v in files.items()},
            }
        )
    )


@pytest.mark.parametrize(
    "after,high,direction",
    [(0, 100, "increasing"), (100, 0, "decreasing"), (20, 20, "constant"), (30, None, "unknown")],
)
def test_configured_direction_stays_distinct_from_motion_and_omitted_values(after, high, direction):
    files = actuator(after=after, high=high)
    original = files.copy()
    result = inspect_outputs(files)
    assert files == original
    assert result["source"] == "drawing-and-saved-parameters"
    assert not result["controller_queries"] and not result["controller_writes"]
    assert not result["production_transfer_qualified"]
    assert "review_sha256" not in result
    assert result["inputs_sha256"] == {str(k): sha(v) for k, v in files.items()}
    (row,) = result["outputs"]
    assert row["drawing"]["minimum_output"] == 20
    assert row["saved"]["configured_direction"] == direction
    assert row["saved"]["minimum_output"] == after
    assert row["saved"]["maximum_output"] == high
    assert row["saved"]["terminal"] == "CO OUT4"
    assert row["saved"]["stroke_seconds"] == 85
    assert row["saved"]["slot_a"] == 4 and row["saved"]["slot_b"] is None
    assert ("minimum_output" in row["changed_fields"]) == (after != 20)
    assert not row["saved"]["restore_bits"]


def test_drawing_view_never_claims_merged_values_or_a_null_command():
    files = actuator()
    raw = inspect_outputs({3: files[3]})
    assert raw["source"] == "drawing-only"
    (row,) = raw["outputs"]
    assert row["saved"] is None and row["changed_fields"] is None
    assert row["drawing"]["configured_direction"] == "increasing"
    for part in (11, 12):
        with pytest.raises(ValueError, match="complete"):
            inspect_outputs({3: files[3], part: files[part]})


@pytest.mark.parametrize("where", ["both", "directory"])
def test_value_mask_is_an_inspection_not_an_active_priority_or_omitted_field_qualification(where):
    existing = encoded(BitString([0] * 16)) if where == "both" else None
    fs = dict(
        zip(
            (3, 11, 12),
            fixture(b"\x1e\x83\x00\x02\x81\x1f\x00\x00\x00", existing=existing),
            strict=True,
        )
    )
    (row,) = inspect_outputs(fs)["analog_value_masks"]
    assert row["drawing"]["object"] == "analog-value,81"
    assert row["drawing"]["restore_bits"] == ("0" * 16 if existing else None)
    assert row["saved"]["restore_bits"] == "0000001010000001"
    assert row["changed_fields"] == ["restore_bits"]
    if existing is None:
        with pytest.raises(ValueError, match="526:721"):
            merged(fs)


def test_active_output_pair_and_single_value_mask_do_not_collide_at_the_same_instance():
    files, _ = paired_output([mask_row(0x0F), mask_row(0x4F, b"\x00\x04")])
    app = bytearray(files[3])
    row = native_record(526, 34, [(75, encoded(ObjectIdentifier((2, 34))))])
    struct.pack_into("<I", app, 10, struct.unpack_from("<I", app, 10)[0] + 1)
    app.extend(struct.pack("<H", len(row) + 2) + row)
    files[3] = bytes(app)
    entry = mask_row(0x4F, b"\x20\x00", oid_type=2, cid=526)
    files[11] += entry
    result = inspect_outputs(files)
    assert result["outputs"][0]["saved"]["restore_bits"] == "0000000000000100"
    assert result["analog_value_masks"][0]["saved"]["restore_bits"] == "0010000000000000"
    files[11] += entry
    with pytest.raises(ValueError, match="duplicated"):
        inspect_outputs(files)


def test_historical_flow_results_stay_inspection_only():
    files = wired(zone_source(), version=60)
    files[11] += static_row(3668, 8, b"\x82\x00\x80") + static_row(3669, 22, pair(2, 15, 20))
    report = inspect_outputs(files)
    assert report["historical_box_flow_fields"] == 2
    assert not report["production_transfer_qualified"]
    with pytest.raises(ValueError, match="Unsupported inline"):
        merged(files)


@pytest.mark.parametrize("acs,firmware", [(66, "10.0.0.2125"), (67, "11.0.2.8")])
def test_cv_uses_the_retained_identity_and_checks_the_whole_capture(acs, firmware):
    files = source(acs=acs, saved_versions=[(4128, acs), (4129, 65)])
    ident = {**identity(), "firmware-revision": firmware}
    original = files.copy()
    data = manifest(files, ident)
    result = inspect_outputs(files, manifest=data)
    assert result["device"] == ident["device"]
    assert result["manifest_sha256"] == sha(data)
    assert result["outputs"] and all(r["saved"] for r in result["outputs"])
    assert files == original and not result["production_transfer_qualified"]
    with pytest.raises(ValueError, match="identity"):
        inspect_outputs(files)
    for key in files:
        with pytest.raises(ValueError, match="retained manifest"):
            inspect_outputs({**files, key: files[key] + b"!"}, manifest=data)
    with pytest.raises(ValueError, match="identity|format"):
        inspect_outputs(files, manifest=manifest(files, {**ident, "firmware-revision": "other"}))
    with pytest.raises(ValueError, match="integrity"):
        inspect_outputs(files, manifest=data.replace(b"Authored", b"Changed"))


@pytest.mark.parametrize(
    "edit",
    [
        {"external": 2},
        {"replace": {3478: Unsigned(82)}},
        {"replace": {653: Real(float("nan"))}},
        {"replace": {31: Unsigned(5)}},
        {"replace": {721: BitString([0] * 8)}},
    ],
)
def test_wrong_or_nonfinite_native_fields_are_not_reported_as_verified(edit):
    with pytest.raises(ValueError):
        inspect_outputs(actuator(**edit))


@pytest.mark.parametrize("change", ["model", "name", "instance", "missing", "size"])
def test_legacy_manifest_needs_the_same_output_source(change):
    files = actuator()
    ident = {**identity(), "model-name": "UNLISTED-MODEL", "firmware-revision": "test"}
    baseline = manifest(files, ident)
    assert inspect_outputs(files, manifest=baseline)["device"] == ident["device"]
    altered = json.loads(baseline)
    altered.pop("evidence_sha256")
    if change == "missing":
        del altered["files"]["12"]
    elif change == "size":
        altered["files"]["12"]["bytes"] += 1
    else:
        prop = {"model": "model-name", "name": "object-name", "instance": "device"}[change]
        altered["identity"][prop] = "different"
    with pytest.raises(ValueError, match="manifest|identity"):
        inspect_outputs(files, manifest=json_bytes(evidence(altered)))


def test_corrupt_dynamic_storage_cannot_fall_back_to_the_drawing():
    files = actuator()
    assert inspect_outputs({3: files[3]})["outputs"]
    files[12] = files[12][:-1] + bytes([files[12][-1] ^ 1])
    with pytest.raises(ValueError):
        inspect_outputs(files)


def test_archived_mask_and_active_pair_show_separate_values():
    files, _ = paired_output(
        [mask_row(0x0F, b"\x00\x01"), mask_row(0x4F, b"\x80\x10")],
        base_bits=[1] * 16,
    )
    (point,) = inspect_outputs(files)["outputs"]
    assert point["drawing"]["restore_bits"] == "1" * 16
    assert point["saved"]["restore_bits"] == "1000000000010000"
    assert point["changed_fields"] == ["restore_bits"]


def test_captured_analog_value_mask_keeps_the_active_value_after_a_description_pair():
    data, _ = paired_output([mask_row(0x0F), mask_row(0x4F)])
    app = bytearray(data[3])
    value = native_record(526, 34, [(75, encoded(ObjectIdentifier((2, 34))))])
    struct.pack_into("<I", app, 10, struct.unpack_from("<I", app, 10)[0] + 1)
    app.extend(struct.pack("<H", len(value) + 2) + value)
    data[3] = bytes(app)
    entries = []
    for flag, name in ((0x0F, "Previous"), (0x4F, "New name")):
        body = b"\x1e" + encoded(CharacterString(name)) + b"\x1f\x00\x00"
        entries.append(mask_row(flag, oid_type=2, pid=28, cid=526, datatype=7, payload=body))
    data[11] += b"".join(entries) + mask_row(0x4F, b"\x00\x00", oid_type=2, cid=526)
    (value,) = inspect_outputs(data)["analog_value_masks"]
    assert value["saved"]["restore_bits"] == "0" * 16
    assert value["drawing"]["restore_bits"] is None


def test_local_command_does_not_export_or_mix_saved_and_raw_files(tmp_path, monkeypatch, capsys):
    files = actuator()
    for k, v in files.items():
        (tmp_path / str(k)).write_bytes(v)
    args = ["bms-tool", "inspect-native-outputs", "--application", str(tmp_path / "3")]
    saved = ["--static", str(tmp_path / "11"), "--dynamic", str(tmp_path / "12")]
    for extra, current in [(saved, files), (["--drawing-only"], {3: files[3]})]:
        monkeypatch.setattr(sys, "argv", args + extra)
        main()
        assert json.loads(capsys.readouterr().out) == inspect_outputs(current)
    for extra in [[], saved + ["--drawing-only"], saved[:-1] + [saved[1]], saved[0:2]]:
        monkeypatch.setattr(sys, "argv", args + extra)
        with pytest.raises(ValueError):
            main()
    monkeypatch.setattr(sys, "argv", args + saved + ["--output", str(tmp_path / "copy")])
    with pytest.raises(SystemExit):
        main()
    assert {int(p.name): p.read_bytes() for p in tmp_path.iterdir()} == files
