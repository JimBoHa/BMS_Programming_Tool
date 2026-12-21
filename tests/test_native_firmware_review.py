"""Synthetic images exercise protocol behavior without asserting field compatibility."""

import json
import struct
import sys

import pytest
from bms_tool.__main__ import main
from bms_tool.moi_identity import MoiIdentity
from bms_tool.native_firmware_review import review_archives, review_paths
from bms_tool.native_snapshot_restore import merged

from .test_moi_parameters import parameters_source
from .test_native_applications import native_link as native_link
from .test_native_default_transfer import real_slot
from .test_native_snapshot_restore import apply_request, saved_request


async def capture(link, operation):
    _, _, _, native, target = link
    data = await native.capture(**target, operation_id=operation)
    return native.storage.export(data["id"])


@pytest.mark.parametrize("versions", [(60, 60), (62, 62), (66, 65), (67, 65), (88, 86)])
async def test_generic_replay_and_restore_do_not_depend_on_selector(native_link, versions):
    peer, _, _, native, target = native_link
    peer.metadata["firmware-revision"] = "authored-release"
    peer.files = dict(zip((3, 11, 12), parameters_source(cid=194, versions=versions), strict=True))
    first = await native.capture(**target, operation_id="capture-first")
    old, files = native.storage.load(first["id"])
    desired = merged(files)[1]
    raw = native.storage.export(first["id"])
    report = review_archives(raw)
    assert report["format_versions"] == dict(zip(("acs", "dmcs"), versions, strict=True))
    assert report["firmware"] == "authored-release"
    assert report["saved_application_parameters"] == 7
    assert report["saved_parameters_replayed"]
    assert not report["controller_queries"] and not report["field_transfer_enabled"]
    assert not report["restart_verified"]
    assert "Authored controller" not in json.dumps(report)
    second = await capture(native_link, "capture-second")
    comparison = review_archives(raw, second)["comparison"]
    assert comparison["settings_match"] and comparison["all_files_identical"]
    real_slot(peer.files, 4, struct.pack(">f", 22.5))
    changed = await capture(native_link, "capture-changed")
    drift = review_archives(raw, changed)["comparison"]
    assert drift["application_file_match"] and not drift["settings_match"]
    assert not drift["effective_image_match"]
    assert "review_required" in drift
    assert not any(e[0] == "write" for e in peer.events)
    # The independent, existing retained-application workflow still needs an
    # explicit review and two confirmations. Author the storage reload separately.
    from .test_native_snapshot_restore import consume_historical_storage

    consume_historical_storage(peer, files)
    plan = await native.preview_snapshot_restore(
        **target, **saved_request(old), operation_id="review-restoration"
    )
    result = await native.apply_snapshot_restore(**apply_request(plan))
    assert result["result"]["status"] == "verified"
    assert MoiIdentity(peer.files[3]).data == desired.data
    assert peer.files[11] == files[11] and peer.files[12] == files[12]
    assert peer.events.count(("state", "end-restore")) == 1


async def test_different_firmware_and_duplicate_capture_refused(native_link):
    peer, *_ = native_link
    first = await capture(native_link, "capture-old")
    same_release = await capture(native_link, "capture-same")
    with pytest.raises(ValueError, match="later"):
        review_archives(same_release, first)
    peer.metadata["firmware-revision"] = "12.0.1.34"
    later = await capture(native_link, "capture-next")
    with pytest.raises(ValueError, match="different, later"):
        review_archives(first, first)
    with pytest.raises(ValueError, match="firmware"):
        review_archives(later, first)
    with pytest.raises(ValueError, match="firmware"):
        review_archives(first, later)
    assert not any(e[0] == "write" for e in peer.events)


async def test_review_cli_is_read_only_and_reports_changed_settings(
    native_link, tmp_path, capsys, monkeypatch
):
    peer, *_ = native_link
    file = tmp_path / "first.zip"
    file.write_bytes(await capture(native_link, "capture-original"))
    real_slot(peer.files, 4, struct.pack(">f", 18.5))
    later = tmp_path / "later.zip"
    later.write_bytes(await capture(native_link, "capture-later"))
    events = list(peer.events)
    monkeypatch.setattr(
        sys, "argv", ["bms_tool", "firmware-review", str(file), "--after", str(later)]
    )
    with pytest.raises(SystemExit) as e:
        main()
    assert e.value.code == 1
    assert not json.loads(capsys.readouterr().out)["comparison"]["settings_match"]
    assert events == peer.events


def test_bare_image_never_infers_firmware_or_replay(tmp_path):
    path = tmp_path / "file3.bin"
    path.write_bytes(parameters_source()[0])
    result = review_paths(path, image=True)
    assert result["firmware"] is None
    assert not result["saved_parameters_replayed"]
    with pytest.raises(ValueError):
        review_paths(path, after=path, image=True)
    with pytest.raises(ValueError):
        review_paths(path)
    path.write_bytes(b"")
    with pytest.raises(ValueError, match="Empty"):
        review_paths(path, image=True)


@pytest.mark.parametrize("value", [0, 1])
async def test_acs68_sensor_backup_replays_without_programming(native_link, value):
    from bacpypes3.primitivedata import CharacterString, ObjectIdentifier, Unsigned
    from bms_tool.mstp import header_crc
    from bms_tool.native_inputs import archive

    from .test_controller_application import encoded, native_record

    peer, *_ = native_link
    data, static, dynamic = parameters_source(cid=194, versions=(68, 65))
    app = MoiIdentity(data)
    sensor = native_record(
        910,
        101,
        [
            (32527, encoded(CharacterString("controller/sensor"))),
            (75, encoded(ObjectIdentifier((910, 101)))),
            (2858, encoded(Unsigned(201))),
        ],
    )
    rows = [app.data[r["offset"] : r["end_offset"]] for r in app.records]
    slot = struct.pack(">HIHBBHHH", 16, 910 << 22 | 101, 518, 0x6F, 1, 910, len(dynamic), 0)
    flag = bytes([value])
    peer.files = {
        3: archive(app, [*rows, sensor]),
        11: static + slot,
        12: dynamic + flag + bytes([header_crc(flag) ^ 255]),
    }
    original = dict(peer.files)
    raw = await capture(native_link, "capture-saved-sensor")
    report = review_archives(raw)
    restored = merged(original)[1].reader.records["controller/sensor"]
    assert restored["properties"][518]["scalar"] == {"datatype": "Boolean", "value": bool(value)}
    assert report["saved_parameters_replayed"] and not report["field_transfer_enabled"]
    assert peer.files == original and not any(event[0] == "write" for event in peer.events)
