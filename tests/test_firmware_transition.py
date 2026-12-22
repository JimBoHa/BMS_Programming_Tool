"""Controller upgrades are compared offline, distinct from restoring the same firmware."""

import json
import struct
import sys
from copy import deepcopy

import pytest
from bms_tool.__main__ import main
from bms_tool.firmware_transition import build_number, review_transition, same_controller
from bms_tool.native_firmware_review import review_paths

from .test_moi_parameters import parameters_source
from .test_native_applications import native_link as native_link
from .test_native_default_transfer import real_slot
from .test_native_firmware_review import capture


@pytest.mark.parametrize(
    "bad", ["12.0.2", "12.0.02.11", "12.0.2.11x", "0.1.1.1", "1.2.3.65536", None]
)
def test_only_explicit_builds(bad):
    with pytest.raises(ValueError):
        build_number(bad)


@pytest.mark.parametrize(
    "part",
    ["device", "model-name", "vendor-identifier", "object-name", "address", "router", "dnet"],
)
def test_pinned_identity_and_route(part):
    left = {
        "target": {"device": "device,1", "address": "12:8", "router": "example", "dnet": 12},
        "identity": {
            "device": "device,1",
            "object-name": "Example",
            "vendor-identifier": 5,
            "model-name": "Generic",
        },
        "request": {"restore_capture_id": "a"},
        "captured_at": "2026-01-01T01:00:00+00:00",
    }
    right = deepcopy(left)
    right["captured_at"] = "2026-01-01T01:01:00+00:00"
    right["request"]["restore_capture_id"] = "b"
    same_controller(left, right)
    right["target" if part in ("address", "router", "dnet") else "identity"][part] = "changed"
    with pytest.raises(ValueError, match="identity"):
        same_controller(left, right)


async def test_cross_release_cli(native_link, tmp_path, capsys, monkeypatch):
    peer, *_ = native_link
    prior = tmp_path / "prior.zip"
    later = tmp_path / "later.zip"
    peer.metadata["firmware-revision"] = "11.0.2.8"
    peer.files = dict(zip((3, 11, 12), parameters_source(cid=194, versions=(67, 65)), strict=True))
    prior.write_bytes(await capture(native_link, "capture-prior"))
    peer.files = dict(
        zip((3, 11, 12), parameters_source(cid=194, versions=(68, 65), modules=4), strict=True)
    )
    real_slot(peer.files, 4, struct.pack(">f", 21.5))
    peer.metadata.update(
        {"firmware-revision": "12.0.2.11", "application-software-version": "updated"}
    )
    later.write_bytes(await capture(native_link, "capture-newer"))
    calls = peer.events.copy()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "bms_tool",
            "firmware-compare",
            str(prior),
            str(later),
            "--expected-firmware",
            "12.0.2.11",
        ],
    )
    with pytest.raises(SystemExit) as ex:
        main()
    assert ex.value.code == 1
    report = json.loads(capsys.readouterr().out)
    assert report["review_required"]
    assert all(
        report[f] is False
        for f in (
            "boot_code_verified",
            "restart_verified",
            "field_transfer_enabled",
            "controller_queries",
            "published_points_verified",
        )
    )
    delta = report["comparison"]
    assert delta["removed_objects"] == [{"class": 204, "instance": 44}]
    assert not delta["added_objects"]
    assert any(p["property"] == 4128 for p in delta["properties"])
    assert delta["saved_fields_missing_or_changed"]
    with pytest.raises(ValueError, match="firmware"):
        review_paths(prior, after=later)
    with pytest.raises(ValueError, match="specified"):
        review_transition(prior, later, "12.0.2.10")
    with pytest.raises(ValueError, match="time order"):
        review_transition(later, prior, "11.0.2.8")
    assert peer.events == calls and not any(e[0] == "write" for e in calls)


async def test_unchanged_and_unsupported_input(native_link, tmp_path):
    peer, *_ = native_link
    path = tmp_path / "before.zip"
    after = tmp_path / "after.zip"
    peer.metadata["firmware-revision"] = "11.0.2.9"
    path.write_bytes(await capture(native_link, "capture-before"))
    peer.metadata["firmware-revision"] = "11.0.2.10"
    after.write_bytes(await capture(native_link, "capture-after"))
    result = review_transition(path, after, "11.0.2.10")
    assert result["comparison"]["effective_image_match"] and not result["review_required"]
    assert result["comparison"]["saved_fields_compared"] == 7
    assert not result["comparison"]["saved_fields_missing_or_changed"]
    assert not result["field_transfer_enabled"]
    with pytest.raises(ValueError, match="time order"):
        review_transition(path, path, "11.0.2.10")
    after.write_bytes(b"application only")
    with pytest.raises(ValueError):
        review_transition(path, after, "11.0.2.10")
