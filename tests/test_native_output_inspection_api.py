"""Retained outputs are a local, hash-bound comparison with no device authority."""

import pytest
from bms_tool.app import create_app
from bms_tool.application_store import encoded
from bms_tool.native_output_inspection import inspect_outputs
from fastapi.testclient import TestClient

from .test_native_backup_records import BASE
from .test_native_output_inspection import actuator
from .test_native_runtime_io import identity, source
from .test_native_signal_compiler import retained

URL = BASE + "/output-settings"


def saved_analog_demo(files):
    import struct

    from bacpypes3.primitivedata import Real
    from bms_tool.moi_identity import MoiIdentity
    from bms_tool.mstp import header_crc
    from bms_tool.native_inputs import archive, encoded, replace_properties

    app = MoiIdentity(files[3])
    body = []
    for row in app.records:
        if row["class_id"] == 241 and app.reader.scalar(row, 2390) == "HTG-O":
            body.append(
                replace_properties(
                    app,
                    row,
                    {652: encoded(Real(100)), 653: encoded(Real(0)), 3478: encoded(Real(80))},
                )
            )
        else:
            body.append(app.data[row["offset"] : row["end_offset"]])
    data = {**files, 3: archive(app, body)}
    for pid, value in [(652, 15), (653, 95)]:
        payload = struct.pack(">f", value)
        data[11] += struct.pack(
            ">HIHBBHHH", 16, (1 << 22) | 16, pid, 0x6F, 4, 241, len(data[12]), 0
        )
        data[12] += payload + bytes([header_crc(payload) ^ 255])
    return data


def test_merged_example_renders_changed_direction():
    from .test_native_parallel_inputs import sample, wired

    output = inspect_outputs(saved_analog_demo(wired(sample())))
    (point,) = [q for q in output["outputs"] if q["drawing"]["name"] == "HTG-O"]
    assert point["drawing"]["configured_direction"] == "decreasing"
    assert point["saved"]["configured_direction"] == "increasing"
    assert point["changed_fields"] == ["minimum_output", "maximum_output", "configured_direction"]


def seed(tmp_path, *, mode="normal", problem=None):
    app = create_app(tmp_path)
    storage = app.state.native_applications.storage
    if mode == "factory":
        files = source(acs=67, saved_versions=[(4128, 67), (4129, 65)])
        ident = {**identity(), "firmware-revision": "11.0.2.8"}
    else:
        files = actuator(low=100, high=0, after=20)
        ident = {**identity(), "model-name": "UNLISTED-MODEL", "firmware-revision": "test"}
    if problem == "storage":
        files[11] = b"unrecognized"
    if problem == "identity":
        ident["device"] = "device,123"
    if problem == "model":
        ident["model-name"] = "OTHER-MODEL"
    snapshot = retained(storage, files, identity=ident, source_identity_matches=mode != "factory")
    request = {"capture_id": snapshot["id"], "snapshot_sha256": snapshot["evidence_sha256"]}
    return app, storage.capture_folder(snapshot["id"]), request, snapshot, files


def post(c, endpoint, request):
    headers = {"X-Studio-Token": c.get("/api/session").json()["token"]}
    return c.post(endpoint, headers=headers, json=request)


@pytest.mark.parametrize("mode", ["normal", "factory"])
def test_checked_output_comparison_binds_the_three_files_to_the_source(tmp_path, mode):
    app, folder, request, snapshot, files = seed(tmp_path, mode=mode)
    before = {p: p.read_bytes() for p in folder.iterdir()}
    with TestClient(app) as c:
        assert c.post(URL, json=request).status_code == 403
        source = post(c, BASE + "/source", request).json()
        raw = post(c, URL, request)
        assert raw.status_code == 200, raw.text
        result = raw.json()
        assert {k: source[k] for k in result if k != "comparison"} == {
            k: v for k, v in result.items() if k != "comparison"
        }
        assert result["comparison"] == inspect_outputs(files, manifest=encoded(snapshot))
        assert result["comparison"]["outputs"]
        assert not result["comparison"]["production_transfer_qualified"]
        assert result["read_only"] and not result["controller_queries"]
        assert not result["identity_verified"] and not result["field_actions"]
        assert not c.get("/api/session").json()["field_network_open"]
    assert before == {p: p.read_bytes() for p in folder.iterdir()}


@pytest.mark.parametrize("key", [3, 11, 12])
def test_output_inspection_cannot_use_replaced_files(tmp_path, key):
    app, folder, request, _, _ = seed(tmp_path)
    with TestClient(app) as c:
        assert post(c, URL, request).status_code == 200
        (folder / f"file-{key}.bin").write_bytes(b"replacement")
        rejected = post(c, URL, request)
        assert rejected.status_code == 422
        assert "integrity" in rejected.json()["detail"]


@pytest.mark.parametrize("problem", ["storage", "identity", "model"])
def test_malformed_saved_source_keeps_the_original_record_reader(tmp_path, problem):
    app, _, request, _, _ = seed(tmp_path, problem=problem)
    with TestClient(app) as c:
        assert post(c, URL, request).status_code == 422
        assert post(c, BASE + "/source", request).status_code == 200
        assert post(c, BASE + "/records", request).status_code == 200
        assert not c.get("/api/session").json()["field_network_open"]


@pytest.mark.parametrize("bad", ["route", "transfer", "stale", "unknown"])
def test_only_capture_id_and_the_current_digest_can_select_saved_outputs(tmp_path, bad):
    app, _, request, _, _ = seed(tmp_path)
    request.update(
        {
            "route": {"address": "other"},
            "transfer": {"apply": True},
            "stale": {"snapshot_sha256": "0" * 64},
            "unknown": {"capture_id": "0" * 32},
        }[bad]
    )
    with TestClient(app) as c:
        assert post(c, URL, request).status_code == 422
        assert not c.get("/api/session").json()["field_network_open"]
