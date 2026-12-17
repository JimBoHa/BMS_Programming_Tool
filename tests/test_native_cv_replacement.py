"""Whole-program review uses authored native records and has no network dependency."""

import json
import zipfile

import pytest
from bms_tool.application_store import PROFILE, encoded, evidence
from bms_tool.moi_identity import MoiIdentity, sha
from bms_tool.native_cv_replacement import main, prepare
from bms_tool.native_inputs import archive
from bms_tool.native_runtime_io import compile_io, effective_source

from .test_native_runtime_io import allocation, identity, movement, source


def fixture():
    files = source(acs=67, saved_versions=[(4128, 67), (4129, 65)], compressed=True)
    target = {**identity(), "firmware-revision": "11.0.2.8"}
    assigned = effective_source(files, target)[0]
    return files, target, assigned


def remove(app, cid):
    return archive(
        app, [app.data[r["offset"] : r["end_offset"]] for r in app.records if r["class_id"] != cid]
    )


def test_replaces_a_program_missing_the_relay_and_adds_contact():
    files, target, program = fixture()
    files[3] = remove(MoiIdentity(files[3]), 239)
    original = files.copy()
    changed, report = prepare(files, target, program.source, edits=[movement(), allocation()])
    assert files == original
    assert report["original_records"] == 3
    assert report["replacement_records"] == 5
    assert report["terminals"]["OUT1"]["name"] == "SF-C"
    assert report["terminals"]["IN2"]["name"] == "SF-S"
    assert report["terminals"]["IN1"]["name"] == "DA-T"
    assert {d["terminal"] for d in report["terminal_changes"]} == {"IN2", "OUT1"}
    assert all(d["before"] is None for d in report["terminal_changes"])
    assert not report["controller_writes"] and not report["activation_verified"]
    assert report["fits_active_file3"] is None
    assert MoiIdentity(changed).instance == program.instance
    assert prepare(files, target, changed)[0] == changed
    # This copy cannot be substituted for a fresh live I/O capture.
    with pytest.raises(ValueError, match="format pair"):
        compile_io({**files, 3: changed}, target, allocation())


def test_saved_sensor_change_requires_rebuilding_even_if_identity_and_slots_match():
    from .test_native_runtime_io import saved_sensor_files

    _, target, _ = fixture()
    old, current = saved_sensor_files(value=0), saved_sensor_files(value=1)
    old_copy, _ = compile_io(old, target, movement())
    with pytest.raises(ValueError, match="saved parameters"):
        prepare(current, target, old_copy)
    refreshed, _ = compile_io(current, target, movement())
    assert prepare(current, target, refreshed)[0] == refreshed


def test_allocation_preserves_the_original_final_drawing_record():
    from bacpypes3.primitivedata import Unsigned
    from bms_tool.native_inputs import encoded as atom
    from bms_tool.native_inputs import native_record

    files, target, a = fixture()
    footer = native_record(127, 1, [(3383, atom(Unsigned(2))), (3384, atom(Unsigned(4)))])
    program = archive(a, [*[a.data[r["offset"] : r["end_offset"]] for r in a.records[:-1]], footer])
    out, _ = prepare(files, target, program, edits=[allocation(), movement()])
    saved = MoiIdentity(out)
    assert saved.records[-2]["class_id"] == 242
    r = saved.records[-1]
    assert saved.data[r["offset"] : r["end_offset"]] == footer


def test_reopen_assigned_copy_with_matching_saved_versions_only():
    files, target, a = fixture()
    current = {**files, 3: a.source}
    out, _ = prepare(current, target, a.source, edits=[movement()])
    assert prepare(current, target, out)[0] == out
    with pytest.raises(ValueError, match="format pair"):
        compile_io(current, target, allocation())
    with pytest.raises(ValueError, match="format versions"):
        prepare({**source(acs=67), 3: a.source}, target, a.source)


def test_review_uses_the_final_program_size_even_when_oversize():
    files, target, a = fixture()
    out, report = prepare(files, target, a.source, edits=[allocation()])
    assert len(out) > len(a.source)
    for delta in (0, -1, 1):
        result, r = prepare(
            files, target, a.source, edits=[allocation()], capacity_bytes=len(out) + delta
        )
        assert result == out and r["copy_sha256"] == report["copy_sha256"]
        assert r["fits_active_file3"] is (delta >= 0)


@pytest.mark.parametrize("limit", [0, -1, True, 1.2, 2**22])
def test_capacity_is_never_inferred_from_another_file(limit):
    f, t, a = fixture()
    with pytest.raises(ValueError, match="capacity"):
        prepare(f, t, a.source, capacity_bytes=limit)


def test_identity_format_and_terminal_conflicts():
    files, target, app = fixture()
    for candidate in (files[3], source(root_id=5136, root_name=target["object-name"])[3]):
        with pytest.raises(ValueError, match="exact Device"):
            prepare(files, target, candidate)
    with pytest.raises(ValueError):
        prepare(files, {**target, "firmware-revision": "unknown"}, app.source)
    with pytest.raises(ValueError):
        prepare(files, target, app.source, edits=[allocation(), allocation()])
    with pytest.raises(ValueError):
        prepare(files, target, app.source, edits=[{**allocation(), "slot": 1}])
    with pytest.raises(ValueError):
        prepare(files, target, app.source, edits=[movement(), movement()])


def test_cli_reopens_pinned_copy_and_never_overwrites(tmp_path, capsys):
    files, target, app = fixture()
    z = tmp_path / "archive.zip"
    m = evidence(
        dict(
            profile=PROFILE,
            id="a" * 32,
            captured_at="2025-01-01T00:00:00Z",
            target={"address": "synthetic"},
            device=target["device"],
            identity=target,
            files={str(k): {"bytes": len(v), "sha256": sha(v)} for k, v in files.items()},
        )
    )
    with zipfile.ZipFile(z, "x") as dest:
        dest.writestr("manifest.json", encoded(m))
        for k, v in files.items():
            dest.writestr(f"file-{k}.bin", v)
    src = tmp_path / "template.moi"
    src.write_bytes(app.source)
    out = tmp_path / "saved.moi"
    edits = tmp_path / "edits.json"
    edits.write_text(json.dumps([movement()]))
    args = [str(z), str(src), "--edits", str(edits)]
    main(args)
    plan = json.loads(capsys.readouterr().out)
    assert not out.exists() and plan["backup_sha256"] == sha(z.read_bytes())
    save = [*args, "--save-copy", str(out), "--review-sha256", plan["review_sha256"]]
    with pytest.raises(ValueError, match="reviewed"):
        main([*save, "--file3-capacity", "9000"])
    assert not out.exists()
    with pytest.raises(ValueError, match="reviewed"):
        main([*save, "--fill-omitted"])
    main(save)
    assert sha(out.read_bytes()) == plan["copy_sha256"]
    with pytest.raises(FileExistsError):
        main(save)
    edits.write_text(json.dumps([allocation()]))
    with pytest.raises(ValueError, match="reviewed"):
        main(save)
    assert sha(out.read_bytes()) == plan["copy_sha256"]


def network_input(a, *, label="NetSensor", sensor=7, bus=2, header=25, kind=0, extra=(), omit=None):
    from bacpypes3.primitivedata import CharacterString, ObjectIdentifier, Unsigned
    from bms_tool.native_inputs import encoded as atom
    from bms_tool.native_inputs import native_record

    def point(cid, instance, ref, oid, props):
        fields = [(32527, CharacterString(ref)), (75, ObjectIdentifier(oid)), *props]
        return native_record(cid, instance, [(k, atom(v)) for k, v in fields])

    trunk = f"{a.ref}/307_{bus}"
    parent = f"{trunk}.627_{sensor}"
    items = {
        307: point(307, bus, trunk, (307, bus), [(2390, CharacterString("SA Bus"))]),
        627: point(627, 7, parent, (627, 7), [(2858, Unsigned(199))]),
        628: point(
            628,
            header,
            parent + ".0_25",
            (kind, 25),
            [
                (2390, CharacterString("Room")),
                (31, CharacterString(label)),
                *((pid, Unsigned(1)) for pid in extra),
            ],
        ),
    }
    return archive(
        a,
        [
            *[a.data[r["offset"] : r["end_offset"]] for r in a.records],
            *[v for k, v in items.items() if k != omit],
        ],
    )


def test_network_analog_input_is_not_an_occupied_local_terminal():
    from bms_tool.native_contact_points import contact_bindings
    from bms_tool.native_runtime_io import local_io_host

    files, target, a = fixture()
    proposal = network_input(a)
    out, report = prepare(files, target, proposal, edits=[allocation()])
    assert report["terminals"]["IN2"]["name"] == "SF-S"
    assert set(report["network_inputs"]["after"]) == {"analog-input,25"}
    assert report["network_inputs"]["after"]["analog-input,25"]["address"] == 199
    assert report["network_inputs"]["before"] == {}
    added = {p["object"]: p for p in report["point_changes"]}
    assert added["analog-input,25"]["before"] is None
    assert added["analog-input,25"]["after"]["name"] == "Room"
    assert added["binary-input,3000002"]["after"]["name"] == "SF-S"
    assert "analog-input,1019" not in added
    assert prepare(files, target, out)[0] == out
    app = MoiIdentity(proposal)
    with pytest.raises(ValueError, match="unrecognized input"):
        contact_bindings(app, local_io_host(app, target)[0])


@pytest.mark.parametrize(
    "bad",
    [
        {"label": "UI IN2"},
        {"header": 24},
        {"kind": 3},
        {"sensor": 8},
        {"bus": 1},
        {"omit": 307},
        {"omit": 627},
        {"extra": (519,)},
        {"extra": (990,)},
        {"extra": (2577,)},
        {"extra": (3645,)},
    ],
)
def test_malformed_network_input_never_frees_a_terminal(bad):
    files, target, a = fixture()
    with pytest.raises(ValueError):
        prepare(files, target, network_input(a, **bad))


def test_noop_replay_can_leave_saved_fields_without_a_destination():
    from .test_native_runtime_io import saved_sensor_files

    _, target, a = fixture()
    files = saved_sensor_files()
    _, report = prepare(files, target, a.source)
    assert report["saved_parameter_replay_verified"]
    coverage = report["saved_parameters"]
    assert coverage["original_count"] == coverage["unchanged_count"] + 1
    assert coverage["unmatched"][0]["class"] == 910
    assert coverage["unmatched"][0]["property"] == 518
    assert coverage["replacement_only"] == []
    assert report["network_sensors"]["before"][0]["class"] == 910
    assert report["network_sensors"]["after"] == []


def input_saved_files():
    import struct

    from bms_tool.mstp import header_crc

    files, target, draft = fixture()
    files[11] += struct.pack(">HIHBBHHH", 16, 1019, 1302, 0x6F, 1, 240, len(files[12]), 0)
    files[12] += bytes([1, header_crc(bytes([1])) ^ 255])
    return files, target, draft


def test_reviewed_completion_only_adds_omitted_backed_up_fields():
    files, target, draft = input_saved_files()
    before = dict(files)
    with pytest.raises(ValueError, match="saved parameters"):
        prepare(files, target, draft.source)
    out, report = prepare(files, target, draft.source, fill_omitted=True)
    assert files == before
    assert report["filled_parameters"] == [{"class": 240, "instance": 1019, "property": 1302}]
    assert report["saved_parameters"]["unmatched"] == []
    assert report["saved_parameters"]["unchanged_count"] == 6
    assert MoiIdentity(out).data == effective_source(files, target)[0].data
    assert prepare(files, target, out, fill_omitted=True)[1]["filled_parameters"] == []
    with pytest.raises(ValueError, match="reviewed|boolean"):
        prepare(files, target, draft.source, fill_omitted="false")


def test_fill_refuses_explicit_settings_or_reused_native_ids():
    from .test_native_runtime_io import saved_sensor_files

    files, target, _ = input_saved_files()
    moved = source(acs=67, input_slot=2, saved_versions=[(4128, 67), (4129, 65)])
    changed = effective_source(moved, target)[0]
    with pytest.raises(ValueError, match="owner"):
        prepare(files, target, changed.source, fill_omitted=True)
    stale = effective_source(saved_sensor_files(value=0), target)[0]
    with pytest.raises(ValueError, match="explicit"):
        prepare(saved_sensor_files(value=1), target, stale.source, fill_omitted=True)


@pytest.mark.parametrize("value", [0, 1])
def test_recover_missing_saved_sensor_flag_checks_completed_owner(value):
    from .test_native_runtime_io import saved_sensor_files, with_sa_mapping

    files = saved_sensor_files(value=value)
    target = {**identity(), "firmware-revision": "11.0.2.8"}
    original = effective_source(files, target)[0]
    source_files = source(acs=67, saved_versions=[(4128, 67), (4129, 65)])
    draft = effective_source(with_sa_mapping(source_files), target)[0]
    assert 518 not in draft.reader.records["8-1/307_2.910_999"]["properties"]
    with pytest.raises(ValueError, match="saved parameters"):
        prepare(files, target, draft.source)
    out, report = prepare(files, target, draft.source, fill_omitted=True)
    assert report["filled_parameters"] == [{"class": 910, "instance": 999, "property": 518}]
    assert report["saved_parameters"]["unmatched"] == []
    assert MoiIdentity(out).data == original.data
    assert prepare(files, target, out, fill_omitted=True)[1]["filled_parameters"] == []
    moved = effective_source(with_sa_mapping(source_files, duplicate=True), target)[0]
    with pytest.raises(ValueError, match="owner"):
        prepare(files, target, moved.source, fill_omitted=True)


def test_replacement_reports_each_sensor_channel_even_when_its_public_id_stays_the_same():
    from bacpypes3.primitivedata import CharacterString, ObjectIdentifier, Real

    from .test_controller_application import encoded as encode_value
    from .test_controller_application import native_record
    from .test_native_runtime_io import saved_sensor_files

    files = saved_sensor_files()
    target = {**identity(), "firmware-revision": "11.0.2.8"}
    original = effective_source(files, target)[0]
    rows = [original.data[r["offset"] : r["end_offset"]] for r in original.records]
    owner = next(
        i
        for i, r in enumerate(original.records)
        if original.reader.scalar(r, 75) == "analog-value,777"
    )
    rows[owner] = native_record(
        527,
        777,
        [
            (32527, encode_value(CharacterString("8-1/network-value"))),
            (75, encode_value(ObjectIdentifier((2, 777)))),
            (2390, encode_value(CharacterString("Room adjustment"))),
            (69, encode_value(Real(-1.0))),
            (65, encode_value(Real(1.0))),
            (104, encode_value(Real(0.0))),
        ],
    )
    proposed = archive(original, rows)
    _, report = prepare(files, target, proposed)
    old, new = [report["network_sensors"][phase][0]["mappings"][0] for phase in ("before", "after")]
    assert old["local"] == new["local"] == "analog-value,777"
    assert old["remote"] == new["remote"] == "analog-input,0"
    assert old["minimum"] is None and old["maximum"] is None
    assert (new["minimum"], new["maximum"], new["relinquish_default"]) == (-1.0, 1.0, 0.0)
    assert new["name"] == "Room adjustment"
