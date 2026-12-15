"""Only authored controller backups on an isolated BACnet peer. No equipment writes."""

import httpx
import pytest
from bms_tool.app import create_app
from bms_tool.moi_identity import MoiIdentity, sha
from bms_tool.native_backup_records import NativeBackupRecords
from bms_tool.native_inline_draft import RetainedDraft, valve_class
from bms_tool.native_inline_grouped import GroupedReview
from bms_tool.native_parallel_archive import archive_fan, verified_selection
from bms_tool.native_parallel_sequence import compile_parallel
from pydantic import ValidationError

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_monitor import observation_peer
from .test_native_parallel_follower import MASTER, follower
from .test_native_parallel_inputs import wired
from .test_native_parallel_reheat import FIRST, sample
from .test_native_parallel_speed import speed_source
from .test_native_parallel_zone import zone_source


def snapshot(files):
    app = MoiIdentity(files[3])
    device = f"device,{app.instance}"
    return {
        "id": "c" * 32,
        "device": device,
        "evidence_sha256": "4" * 64,
        "target": {"address": "8:17", "router": "192.0.2.17", "dnet": 8},
        "identity": {
            "device": device,
            "model-name": app.summary()["model"],
            "firmware-revision": "6.2.2.6",
            "vendor-identifier": 5,
        },
        "source_identity_matches": True,
    }


CASES = [
    (sample, "relay", {}),
    (speed_source, "variable-speed", {"variable_speed": True}),
    (zone_source, "zone-state", {"zone_state": True}),
    (follower, "follower", {"master_instance": MASTER}),
]


@pytest.mark.parametrize("builder,mode,selection", CASES)
def test_saved_fan_matches_one_local_drawing(builder, mode, selection):
    files = wired(builder())
    before = files.copy()
    snap = snapshot(files)
    choice = archive_fan(snap, files)
    assert choice["available"] and choice["fan_mode"] == mode
    assert choice["points"]["fan_status"] == {
        "name": "SF-S",
        "object": "binary-input,812",
        "terminal": "UI IN2",
    }
    assert choice["points"]["valve"]["name"] == "HTG-O"
    assert choice["points"]["duct"]["terminal"] == "UI IN1"
    assert choice["master_instance"] == selection.get("master_instance")
    assert len(choice["master_bindings"]) == (4 if builder is follower else 0)
    assert choice["physical_proof_verified"] is False
    assert choice["production_transfer_qualified"] is False
    assert choice["controller_queries"] is False
    assert choice["inputs_sha256"] == {str(i): sha(f) for i, f in files.items()}
    assert valve_class(snap, files[3]) is None
    assert files == before


@pytest.mark.parametrize("terminal", [1, 2])
def test_fan_and_temperature_assignments_come_from_the_saved_speed_drawing(terminal):
    files = wired(speed_source(contact=terminal))
    choice = archive_fan(snapshot(files), files)
    assert choice["points"]["fan_status"]["terminal"] == f"UI IN{terminal}"
    assert choice["points"]["duct"]["terminal"] == f"UI IN{3 - terminal}"
    assert choice["points"]["fan_command"]["name"] == "SF-O"


@pytest.mark.parametrize(
    "source",
    [
        lambda: wired(sample(), missing=True),
        lambda: wired(sample(), version=60),
        lambda: wired(sample(wrong_polarity=True)),
        lambda: wired(sample(miswire=True)),
        lambda: wired(follower("MSTRFLOW-S")),
        lambda: wired(zone_source(fault="bypass")),
    ],
)
def test_ambiguous_or_missing_fan_path_cannot_start_an_archive_copy(source):
    files = source()
    snap = snapshot(files)
    result = archive_fan(snap, files)
    assert not result["available"] and result["reason"] and "binding_sha256" not in result
    with pytest.raises(ValueError, match="Reopen"):
        verified_selection(snap, files, "a" * 64)


@pytest.mark.parametrize("added", [(10, 85, 8, 513), (8, 8000, 11, 7011)])
def test_local_relay_review_rejects_competing_fan_drivers(added):
    from bacpypes3.primitivedata import Unsigned
    from bms_tool.native_inline_monitor import atoms
    from bms_tool.native_inputs import archive, raw_property, replace_properties

    files = wired(sample())
    app = MoiIdentity(files[3])
    rows = []
    for row in app.records:
        if row["class_id"] == 575:
            values = raw_property(app, row, 3118)[:-1] + b"\x3e" + atoms(Unsigned, added) + b"\x3f"
            rows.append(replace_properties(app, row, {3118: values}))
        else:
            rows.append(app.data[row["offset"] : row["end_offset"]])
    altered = {**files, 3: archive(app, rows)}
    report = archive_fan(snapshot(altered), altered)
    assert not report["available"] and "competing source" in report["reason"]


def test_assignment_is_bound_to_the_actual_capture_and_route():
    files = wired(sample("FX-PCV1630-0"))
    snap = snapshot(files)
    bound = archive_fan(snap, files)["binding_sha256"]
    assert archive_fan({**snap, "source_identity_matches": False}, files) is None
    assert archive_fan(snap, {3: files[3]}) is None
    unsupported = {**snap["identity"], "firmware-revision": "unverified"}
    assert archive_fan({**snap, "identity": unsupported}, files) is None
    for change in (
        {"id": "f" * 32},
        {"evidence_sha256": "1" * 64},
        {"device": "device,71"},
        {"target": {**snap["target"], "address": "8:19"}},
        {"identity": {**snap["identity"], "device": "device,19"}},
    ):
        with pytest.raises(ValueError, match="Reopen"):
            verified_selection({**snap, **change}, files, bound)
    with pytest.raises(ValueError, match="Reopen"):
        verified_selection(snap, wired(zone_source()), bound)


def test_archive_choice_is_exclusive_to_the_local_parallel_review():
    snap = snapshot(wired(sample()))
    request = {
        **snap["target"],
        "device": snap["device"],
        "operation_id": "archive-check",
        "capture_id": snap["id"],
        "snapshot_sha256": snap["evidence_sha256"],
        "prototype_source": "built-in",
        "first_instance": FIRST,
        "sampling": "alternating-pulses",
        "layout": "ordered-activities",
        "parallel_fan": True,
        "parallel_archive_sha256": "a" * 64,
    }
    RetainedDraft(**request)
    RetainedDraft(**request, check_fan_output=True)
    for patch in [
        {"check_fan_output": 1},
        {"check_fan_output": "true"},
        {"check_fan_output": True, "parallel_archive_sha256": None},
        {"parallel_fan": False},
        {"layout": "flat"},
        {"sampling": "clock-edge"},
        {"prototype_source": "capture"},
        {"parallel_archive_sha256": "unknown"},
    ]:
        with pytest.raises(ValidationError):
            RetainedDraft(**{**request, **patch})
    with pytest.raises(ValidationError) as exc:
        GroupedReview(**request)
    assert any(
        e["loc"] == ("parallel_archive_sha256",) and e["type"] == "extra_forbidden"
        for e in exc.value.errors()
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("builder,mode,selection", CASES)
async def test_closed_interface_rebuild_and_download(
    native_link, tmp_path, builder, mode, selection
):
    peer, _, _, service, target = native_link
    observation_peer(peer, "", model="MS-VMA1630-0")
    peer.files = wired(builder())
    capture = await service.capture(**target, operation_id="fan-archive-capture")
    await service.bacnet.disconnect()
    before = list(peer.events)
    key = {"capture_id": capture["id"], "snapshot_sha256": capture["snapshot_evidence_sha256"]}
    record = NativeBackupRecords(service.storage).source(key)
    assert "inline_draft_profile" not in record
    fan = record["parallel_archive"]
    assert fan["available"] and fan["fan_mode"] == mode
    body = {
        **key,
        **target,
        "parallel_fan": True,
        "parallel_archive_sha256": fan["binding_sha256"],
        "operation_id": "fan-archive-review",
        "first_instance": FIRST,
        "prototype_source": "built-in",
        "sampling": "alternating-pulses",
        "layout": "ordered-activities",
        "purpose": "control",
        "include_identifier_counts": True,
        "low_gain": True,
    }
    app = create_app(tmp_path)
    url = "/api/bacnet/controller/native-application/inline-sequence/draft"
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client,
    ):
        client.headers["X-Studio-Token"] = (await client.get("/api/session")).json()["token"]
        reviewed = await client.post(url + "/review", json=body)
        assert reviewed.status_code == 200, reviewed.text
        data = reviewed.json()
        assert data["parallel_archive"] == fan and data["profile"] == fan["draft_profile"]
        assert data["comparison"]["fan_wiring_unchanged"] is True
        assert data["comparison"]["changed_connections"] == 1
        assert data["comparison"]["destination"] == "HTG-O"
        assert not data["physical_proof_verified"] and not data["production_transfer_qualified"]
        assert data["controller_queries"] is False
        export = {**body, "review_sha256": data["review_sha256"]}
        payload = await client.post(url + "/export", json=export)
        assert payload.status_code == 200, payload.text[:128]
        assert "parallel-reheat-draft.moi" in payload.headers["content-disposition"]
        assert (
            payload.content
            == compile_parallel(peer.files, FIRST, purpose="control", low_gain=True, **selection)[0]
        )
        assert sha(payload.content) == data["compilation"]["candidate_sha256"]
        # Comparison binds the decoded drawing. The file digest above covers
        # its complete archive, including compression and metadata.
        assert sha(MoiIdentity(payload.content).data) == data["comparison"]["controlled_sha256"]
        for patch in ({"purpose": "observe"}, {"parallel_archive_sha256": "e" * 64}):
            refused = await client.post(url + "/export", json={**export, **patch})
            assert refused.status_code == 422
        enabled = {**body, "check_fan_output": True}
        updated = await client.post(url + "/review", json=enabled)
        assert updated.status_code == 200
        description = updated.json()
        assert description["review_sha256"] != data["review_sha256"]
        assert (
            description["effective_fan_output"]["object"] == fan["points"]["fan_command"]["object"]
        )
        for invalid in (
            {**export, "check_fan_output": True},
            {**body, "review_sha256": description["review_sha256"]},
        ):
            refused = await client.post(url + "/export", json=invalid)
            assert refused.status_code == 422
        copied = await client.post(
            url + "/export", json={**enabled, "review_sha256": description["review_sha256"]}
        )
        assert copied.status_code == 200
        assert (
            copied.content
            == compile_parallel(
                peer.files,
                FIRST,
                purpose="control",
                low_gain=True,
                check_fan_output=True,
                **selection,
            )[0]
        )
        assert copied.content != payload.content
        if mode == "relay":
            observe = await client.post(
                url + "/review", json={**body, "purpose": "observe", "low_gain": False}
            )
            assert observe.status_code == 200 and observe.json()["compilation"]["shadow"]
            assert "comparison" not in observe.json()
    assert list(peer.events) == before
