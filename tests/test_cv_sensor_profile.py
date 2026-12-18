"""Authored SA registrations and application pairs. No field files or connections."""

import json
import zipfile

import pytest
from bacpypes3.primitivedata import (
    CharacterString,
    ClosingTag,
    Enumerated,
    ObjectIdentifier,
    OpeningTag,
    TagList,
    Unsigned,
)
from bms_tool.application_store import PROFILE, evidence
from bms_tool.application_store import encoded as manifest_bytes
from bms_tool.moi_identity import MoiIdentity, sha
from bms_tool.native_cv_replacement import main, prepare
from bms_tool.native_inputs import archive, raw_property
from bms_tool.native_runtime_io import effective_source

from .test_controller_application import encoded, native_record
from .test_native_cv_replacement import fixture
from .test_native_runtime_io import movement


def registration(model):
    return bytes(
        TagList(
            [
                *Enumerated(1).encode(),
                *Unsigned(2).encode(),
                *Enumerated(2).encode(),
                *CharacterString(model).encode(),
                *Enumerated(3).encode(),
                *CharacterString("").encode(),
                *CharacterString("A").encode(),
                *Enumerated(4).encode(),
                *Enumerated(5).encode(),
                *Unsigned(6).encode(),
                OpeningTag(3),
                *ObjectIdentifier((5, 8)).encode(),
                *Enumerated(85).encode(),
                *Unsigned(0).encode(),
                *ObjectIdentifier((8, 1)).encode(),
                ClosingTag(3),
                *CharacterString("Sample").encode(),
                *Unsigned(0).encode(),
                *CharacterString("Z").encode(),
            ]
        )
        .encode()
        .pduData
    )


def mapped(
    app,
    *,
    number=35,
    model="Source",
    address=201,
    bus=2,
    remote=9,
    count=2,
    malformed=False,
    missing=False,
    bad_parent=False,
):
    rows = [app.data[r["offset"] : r["end_offset"]] for r in app.records]
    parent = f"8-1/307_{bus}"
    rows.insert(
        -1,
        native_record(
            307,
            bus,
            [
                (32527, encoded(CharacterString(parent))),
                (75, encoded(ObjectIdentifier((307, bus)))),
            ],
        ),
    )
    channels = []
    for i in range(count):
        local = ObjectIdentifier((2, number * 10 + i))
        rows.insert(
            -1,
            native_record(
                527,
                number * 10 + i,
                [(32527, encoded(CharacterString(f"8-1/value_{i}"))), (75, encoded(local))],
            ),
        )
        channels.extend(
            [
                OpeningTag(3),
                *local.encode(),
                OpeningTag(4),
                *ObjectIdentifier((0, remote + i)).encode(),
                ClosingTag(4),
                ClosingTag(3),
            ]
        )
    profile = encoded(Unsigned(5)) if malformed else registration(model)
    ref = "8-1/307_93" if bad_parent else parent
    fields = [
        (32527, encoded(CharacterString(f"{ref}.910_{number}"))),
        (75, encoded(ObjectIdentifier((910, number)))),
        (2858, encoded(Unsigned(address))),
        (1248, bytes(TagList(channels).encode().pduData)),
    ]
    if not missing:
        fields.append((4872, profile))
    rows.insert(-1, native_record(910, number, fields))
    return archive(app, rows)


def pair(**kw):
    files, identity, _ = fixture()
    files[3] = mapped(MoiIdentity(files[3]))
    _, _, app = fixture()
    assert effective_source(files, identity)[0].instance == app.instance
    return files, identity, mapped(app, number=39, model="Draft", **kw)


def test_review_is_explicit_preserves_draft_mapping_and_changes_only_registration():
    files, target, program = pair(count=1)
    before = files.copy()
    direct, report = prepare(files, target, program)
    assert direct == program and "retained_sensor_profile" not in report
    copy, report = prepare(files, target, program, retain_sensor_profile=True)
    assert files == before and report["controller_writes"] is False
    assert report["copy_sha256"] == sha(copy) != sha(program)
    assert report["retained_sensor_profile"] == {
        "address": 201,
        "source": "910,35",
        "destination": "910,39",
        "property": 4872,
        "original_sha256": sha(registration("Source") + b"\x2f"),
        "proposed_sha256": sha(registration("Draft") + b"\x2f"),
        "retained_channels": 1,
        "omitted_channels": 1,
        "changed": True,
    }
    _, _, app = fixture()
    expected = mapped(app, number=39, model="Source", count=1)
    assert MoiIdentity(copy).data == MoiIdentity(expected).data
    again, review = prepare(files, target, copy, retain_sensor_profile=True)
    assert again == copy and review["retained_sensor_profile"]["changed"] is False


def test_copy_is_still_checked_after_terminal_edit_and_against_capacity():
    files, target, program = pair()
    copy, report = prepare(
        files, target, program, edits=[movement()], capacity_bytes=1, retain_sensor_profile=True
    )
    assert report["fits_active_file3"] is False and report["saved_parameter_replay_verified"]
    assert report["terminal_changes"]
    app = MoiIdentity(copy)
    (sensor,) = [r for r in app.records if r["class_id"] == 910]
    assert raw_property(app, sensor, 4872) == registration("Source") + b"\x2f"


@pytest.mark.parametrize(
    "change",
    [
        {"address": 202},
        {"bus": 4},
        {"remote": 8},
        {"count": 3},
        {"malformed": True},
        {"missing": True},
        {"bad_parent": True},
        {"address": 0},
    ],
)
def test_retention_refuses_incompatible_or_unqualified_sensors(change):
    files, target, program = pair(**change)
    with pytest.raises(ValueError, match="SA |sensor"):
        prepare(files, target, program, retain_sensor_profile=True)


def test_no_sensor_or_nonboolean_selection():
    files, target, app = fixture()
    with pytest.raises(ValueError, match="exactly one"):
        prepare(files, target, app.source, retain_sensor_profile=True)
    with pytest.raises(ValueError, match="boolean"):
        prepare(files, target, app.source, retain_sensor_profile="false")


def test_save_requires_a_review_of_this_profile_option(tmp_path, capsys):
    files, target, program = pair()
    source = tmp_path / "archive.zip"
    manifest = evidence(
        dict(
            profile=PROFILE,
            id="b" * 32,
            captured_at="2025-01-01T00:00:00Z",
            target={"address": "synthetic"},
            device=target["device"],
            identity=target,
            files={str(k): {"bytes": len(v), "sha256": sha(v)} for k, v in files.items()},
        )
    )
    with zipfile.ZipFile(source, "x") as z:
        z.writestr("manifest.json", manifest_bytes(manifest))
        for k, v in files.items():
            z.writestr(f"file-{k}.bin", v)
    draft = tmp_path / "draft.moi"
    draft.write_bytes(program)
    dest = tmp_path / "copy.moi"
    args = [str(source), str(draft)]
    main([*args, "--retain-sensor-profile"])
    report = json.loads(capsys.readouterr().out)
    save = [*args, "--save-copy", str(dest), "--review-sha256", report["review_sha256"]]
    with pytest.raises(ValueError, match="reviewed"):
        main(save)
    assert not dest.exists()
    main([*save, "--retain-sensor-profile"])
    assert sha(dest.read_bytes()) == report["copy_sha256"]
    assert draft.read_bytes() == program
