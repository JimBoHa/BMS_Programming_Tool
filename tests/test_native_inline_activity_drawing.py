"""Round-trip generic nested inline drawings and exercise local review/export."""

import json
import os
import sys
from argparse import Namespace

import pytest
from bacpypes3.primitivedata import CharacterString, Enumerated, ObjectIdentifier
from bms_tool.__main__ import main
from bms_tool.moi_application import _structs
from bms_tool.moi_identity import MoiIdentity, sha
from bms_tool.native_activity_record_order import order_activity_records
from bms_tool.native_inline_activity_drawing import ActivityDrawing, Port
from bms_tool.native_inline_activity_plan import plan_activities
from bms_tool.native_inline_draft import compare_identifiers, compile_draft, local_draft
from bms_tool.native_inline_monitor import record
from bms_tool.native_inline_sequence_62 import LegacyInlineSequenceCompiler
from bms_tool.native_inputs import archive, encoded, raw_property, replace_properties
from bms_tool.native_root_layout import POSITION

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_sequence import authored_source
from .test_native_root_layout_62 import layout_source


def drawing_source(model="FX-PCV1630-0", *, root_layout=False):
    files = layout_source(model) if root_layout else authored_source(model=model)
    app = MoiIdentity(files[3])
    raw = [app.data[r["offset"] : r["end_offset"]] for r in app.records]
    footer = raw.pop() if root_layout else None
    # The minimal flat-sequence fixture intentionally omits the two existing
    # producer ports. A nested drawing must take its type from actual records.
    for label, attr, num in [("DA-T", 8000, 9000), ("Heat demand", 800, 9001)]:
        (host,) = [
            r
            for r in app.records
            if app.reader.scalar(r, 2390) == label and r["class_id"] in (536, 556)
        ]
        ref = app.reader.scalar(host, 32527)
        raw.append(
            record(
                527,
                num,
                2,
                f"{ref}.2_{num}",
                {3365: encoded(Enumerated(attr)), 3670: encoded(Enumerated(233))},
            )
        )
    if footer is not None:
        raw.append(footer)
    return {**files, 3: archive(app, raw)}


def compiler(model="FX-PCV1630-0"):
    files = drawing_source(model=model)
    donor = authored_source(catalog=True, model=model, wide=True)[3]
    program = LegacyInlineSequenceCompiler(files, donor, 200)
    program.body()
    return program


def test_identifier_comparison_tracks_types_repeated_declarations_and_untyped_records():
    original = drawing_source(root_layout=True)[3]
    app = MoiIdentity(original)
    frames = [app.data[r["offset"] : r["end_offset"]] for r in app.records]
    original_scope = app.ref + "/575_1"
    one = record(526, 9800, 2, original_scope + ".2_9800", {})
    same_number_other_type = record(530, 9800, 5, original_scope + ".5_9800", {})
    repeated = record(
        526, 9801, 2, original_scope + ".2_9801", {75: encoded(ObjectIdentifier((2, 9800)))}
    )
    untyped = record(
        526,
        9802,
        2,
        original_scope + ".2_9802",
        {75: encoded(CharacterString("analog-value,9802"))},
    )
    first = archive(app, frames[:-1] + [one] + frames[-1:])
    second = archive(
        app, frames[:-1] + [one, same_number_other_type, repeated, untyped] + frames[-1:]
    )
    counts = compare_identifiers(first, second)
    assert counts["added"] == 1 and counts["removed"] == 0
    assert counts["proposed"] == {k: v + 1 for k, v in counts["original"].items()}
    reverse = compare_identifiers(second, first)
    assert reverse["added"] == 0 and reverse["removed"] == 1


@pytest.mark.parametrize(
    ("model", "sampling", "purpose", "root_layout"),
    [
        ("FX-PCV1630-0", "clock-edge", "control", True),
        ("MS-VMA1630-0", "completed-second", "control", False),
        ("FX-PCV1630-0", "completed-second", "observe", True),
        ("MS-VMA1630-0", "clock-edge", "observe", True),
        ("FX-PCV1630-0", "paired", "observe", False),
        ("MS-VMA1630-0", "paired", "control", False),
    ],
)
def test_grouped_record_order_preserves_records_and_keeps_each_new_subtree_together(
    model, sampling, purpose, root_layout
):
    files = drawing_source(model, root_layout=root_layout)
    donor = authored_source(catalog=True, model=model, wide=True)[3]
    args = (files, donor, 200, purpose)
    legacy, previous = compile_draft(*args, "positioned-activities", sampling)
    ordered, current = compile_draft(*args, "ordered-activities", sampling)
    source, old, new = (MoiIdentity(v) for v in (files[3], legacy, ordered))

    def frames(app):
        return {app.data[r["offset"] + 6 : r["offset"] + 10]: r["sha256"] for r in app.records}

    prior, before, after = (frames(app) for app in (source, old, new))
    assert old.data != new.data and before == after
    assert [oid for oid in after if oid in prior] == list(prior)
    if root_layout:
        assert old.records[-1]["class_id"] == new.records[-1]["class_id"] == 127
    assert previous["compilation"]["new_avs"] == current["compilation"]["new_avs"]
    assert current["compilation"]["activity_layout"]["record_order"] == "parent-first"
    assert current["controller_queries"] is current["production_transfer_qualified"] is False
    refs = [new.reader.scalar(r, 32527) or "" for r in new.records]
    for index, (oid, ref) in enumerate(zip(after, refs, strict=True)):
        if oid in prior:
            continue
        parent = ref.rpartition(".")[0]
        assert refs.index(parent) < index
        children = [i for i, p in enumerate(refs) if p.startswith(ref + ".")]
        assert children == list(range(index + 1, index + 1 + len(children)))
    assert order_activity_records(source, new, current["compilation"]["root_ref"]).source == ordered


def test_grouped_record_order_rejects_an_orphaned_new_pin():
    from bacpypes3.primitivedata import CharacterString

    build = compiler()
    old, report = build.export(shadow=True, grouped=True)
    app = MoiIdentity(old)
    root = report["root_ref"]
    pin = next(
        r
        for r in app.records
        if r["class_id"] == 527
        and (app.reader.scalar(r, 32527) or "").startswith(root + ".536_")
        and app.reader.scalar(r, 32527) not in build.application.reader.records
    )
    records = [
        replace_properties(app, r, {32527: encoded(CharacterString(root + ".absent.pin"))})
        if r is pin
        else app.data[r["offset"] : r["end_offset"]]
        for r in app.records
    ]
    with pytest.raises(ValueError, match="owning Activity"):
        order_activity_records(build.application, MoiIdentity(archive(app, records)), root)


@pytest.mark.parametrize("sampling", ["clock-edge", "paired"])
def test_positioned_additions_clear_originals_and_only_change_root_geometry(sampling):
    files = drawing_source(root_layout=True)
    donor = authored_source(catalog=True, wide=True)[3]
    args = (files, donor, 200, "control")
    prior, _ = compile_draft(*args, "activities", sampling)
    placed, report = compile_draft(*args, "positioned-activities", sampling)
    source, old, new = (MoiIdentity(data) for data in (files[3], prior, placed))
    assert old.data != new.data
    assert [r["sha256"] for r in old.records[:-1]] == [r["sha256"] for r in new.records[:-1]]
    for pid in old.records[-1]["properties"]:
        if pid != 3383:
            assert raw_property(old, old.records[-1], pid) == raw_property(
                new, new.records[-1], pid
            )

    def rows(app):
        return _structs(app.records[-1]["properties"][3383]["tags"], POSITION)

    original, previous, current = (rows(app) for app in (source, old, new))
    assert current[: len(original)] == original
    assert [r[2] for r in current] == [r[2] for r in previous]
    root = report["compilation"]["root_ref"]
    additions = new.reader.diagram(root, retained_activity_refs=True)["blocks"][len(original) :]
    assert {"MAX-DA-T", "VLV-LOCKOUT-CFM"} <= {b["name"] for b in additions}
    assert len(current) == len(original) + len(additions)
    for index in range(len(original), len(current)):
        x, y, _ = current[index]
        assert all(abs(x - px) >= 120 or abs(y - py) >= 72 for px, py, _ in current[:index])


def test_positioned_layout_retains_a_drawing_without_root_coordinates():
    build = compiler()
    previous, _ = build.export(shadow=True, grouped=True)
    positioned, _ = build.export(shadow=True, grouped=True, position_additions=True)
    assert positioned == previous


@pytest.mark.parametrize("model", ["FX-PCV1630-0", "MS-VMA1630-0"])
@pytest.mark.parametrize("shadow", [False, True])
def test_grouped_program_reopens_with_original_points_and_connected_edges(model, shadow):
    build = compiler(model)
    flat, baseline = build.export(shadow=shadow)
    result, report = build.export(shadow=shadow, grouped=True)
    drawing = report["activity_layout"]
    root = baseline["root_ref"]
    original, grouped = MoiIdentity(flat), MoiIdentity(result)
    old = original.reader.diagram(root, retained_activity_refs=True)
    new = grouped.reader.diagram(root, retained_activity_refs=True)
    assert drawing["signal_connections_traced"] == len(old["connections"])
    assert drawing["flat_sha256"] == baseline["candidate_sha256"] == sha(flat)
    assert drawing["flattened_schedule_verified"] and drawing["largest_activity_members"] <= 40
    assert drawing["activities_added"] >= 5 and drawing["boundary_records_added"] > 0
    assert report["root_members"] == len(new["blocks"]) < len(old["blocks"])
    assert (
        len(report["added_objects"]) == len(set(report["added_objects"])) == report["added_records"]
    )
    assert report["candidate_sha256"] == sha(result)
    assert report["new_avs"] == baseline["new_avs"]
    assert report["old_wires_replaced"] == (0 if shadow else 2)
    for r in original.records:
        if r["class_id"] in (239, 241, 251):
            ref = original.reader.scalar(r, 32527)
            assert grouped.reader.records[ref]["sha256"] == r["sha256"]
    assert not report["field_execution_verified"] and not report["production_transfer_qualified"]
    assert {b["name"] for b in new["blocks"]} >= {"VLV-LOCKOUT-CFM", "MAX-DA-T"}


def test_wrong_port_assignment_and_missing_native_member_rejected():
    build = compiler()
    flat, report = build.export(shadow=True)
    drawing = ActivityDrawing(build.application, flat, report)
    candidate, _ = drawing.encode()
    app = MoiIdentity(candidate)
    port = next(key for key in drawing.identifiers if isinstance(key, Port) and key.output)
    name = str(drawing.identifiers[port])
    rec = next(r for r in app.records if app.reader.scalar(r, 75) == name)
    bad = archive(
        app,
        [
            replace_properties(app, r, {3365: encoded(Enumerated(drawing.attributes[port] + 511))})
            if r["offset"] == rec["offset"]
            else app.data[r["offset"] : r["end_offset"]]
            for r in app.records
        ],
    )
    with pytest.raises(ValueError, match="type or assignment"):
        drawing.verify(MoiIdentity(bad))
    with pytest.raises(ValueError, match="unaccounted"):
        plan_activities(build.application, MoiIdentity(flat), {**report, "added_objects": []})


def test_cli_requires_unchanged_review_before_writing_new_local_file(tmp_path, monkeypatch, capsys):
    files = drawing_source()
    paths = [tmp_path / name for name in ("application", "static", "dynamic", "library")]
    backup = [files[3], files[11], files[12], authored_source(catalog=True, wide=True)[3]]
    for path, data in zip(paths, backup, strict=True):
        path.write_bytes(data)
    cli = ["bms-tool", "inline-reheat-draft", "--first-instance", "200"]
    flags = ["application", "static", "dynamic", "prototype"]
    for label, path in zip(flags, paths, strict=True):
        cli.extend(["--" + label, str(path)])
    monkeypatch.setattr(sys, "argv", cli)
    main()
    reviewed = json.loads(capsys.readouterr().out)
    assert not reviewed["controller_queries"] and not reviewed["local_copy_written"]
    assert reviewed["purpose"] == "observe" and reviewed["layout"] == "ordered-activities"
    output = tmp_path / "drawing.moi"
    opts = Namespace(
        **dict(zip(flags, paths, strict=True)),
        first_instance=200,
        layout="activities",
        purpose="control",
        output=output,
        review_sha256=reviewed["review_sha256"],
    )
    with pytest.raises(ValueError, match="Review the current"):
        local_draft(opts)
    assert not output.exists()
    monkeypatch.setattr(
        sys, "argv", cli + ["--output", str(output), "--review-sha256", reviewed["review_sha256"]]
    )
    main()
    assert json.loads(capsys.readouterr().out)["local_copy_written"]
    assert sha(output.read_bytes()) == reviewed["compilation"]["candidate_sha256"]
    with pytest.raises(FileExistsError):
        main()
    output.unlink()

    old = local_draft(
        Namespace(**{**vars(opts), "layout": "activities", "purpose": "observe", "output": None})
    )
    monkeypatch.setattr(
        sys, "argv", cli + ["--output", str(output), "--review-sha256", old["review_sha256"]]
    )
    main()
    assert json.loads(capsys.readouterr().out)["layout"] == "activities"
    assert sha(output.read_bytes()) == old["compilation"]["candidate_sha256"]
    output.unlink()
    monkeypatch.setattr(
        sys, "argv", cli + ["--output", str(output), "--review-sha256", reviewed["review_sha256"]]
    )

    def fail_publish(*args):
        raise OSError("storage unavailable")

    monkeypatch.setattr(os, "link", fail_publish)
    with pytest.raises(OSError, match="storage unavailable"):
        main()
    assert set(tmp_path.iterdir()) == set(paths)
    assert [p.read_bytes() for p in paths] == backup


def test_undeclared_original_output_port_refuses_nested_draft_and_flat_program_still_works():
    source = authored_source()
    program = LegacyInlineSequenceCompiler(source, authored_source(catalog=True, wide=True)[3], 200)
    program.body()
    flat, report = program.export(shadow=True)
    assert report["candidate_sha256"] == sha(flat)
    with pytest.raises(ValueError, match="unique typed native port"):
        program.export(shadow=True, grouped=True)


async def test_retained_draft_http_rechecks_target_source_and_seal_with_interface_closed(
    native_link, tmp_path
):
    import httpx
    from bms_tool.app import create_app
    from bms_tool.native_backup_records import NativeBackupRecords

    from .test_native_inline_monitor import observation_peer

    peer, _, _, service, target = native_link
    observation_peer(peer, "")
    peer.files = authored_source(catalog=True, wide=True)
    donor = await service.capture(**target, operation_id="capture-primitives")
    peer.files = drawing_source(root_layout=True)
    cap = await service.capture(**target, operation_id="capture-application")
    await service.bacnet.disconnect()
    before = list(peer.events)
    selector = {"capture_id": cap["id"], "snapshot_sha256": cap["snapshot_evidence_sha256"]}
    archive = NativeBackupRecords(service.storage).source(selector)
    assert archive["inline_draft_profile"] == "native-inline-local-program-draft/1"
    assert archive["inline_edge_sampling"] is True
    assert archive["inline_completed_second_sampling"] is True
    assert archive["inline_guarded_second_sampling"] is True
    assert archive["inline_positioned_activities"] is True
    assert archive["inline_ordered_activities"] is True
    assert archive["inline_identifier_counts"] is True
    assert archive["inline_primitive_catalogue"] == "inline-primitives-62/1"
    options = {
        **target,
        **selector,
        "prototype_capture_id": donor["id"],
        "prototype_sha256": donor["snapshot_evidence_sha256"],
        "operation_id": "review-offline-copy",
        "purpose": "control",
        "layout": "activities",
        "first_instance": 200,
    }
    app = create_app(tmp_path)
    base = "/api/bacnet/controller/native-application/inline-sequence/draft"
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client,
    ):
        client.headers["X-Studio-Token"] = (await client.get("/api/session")).json()["token"]
        r = await client.post(base + "/review", json=options)
        assert r.status_code == 200, r.text
        report = r.json()
        assert all(report["target"][k] == v for k, v in target.items())
        assert report["capture_id"] == cap["id"] and report["controller_queries"] is False
        assert (
            report["compilation"]["old_wires_replaced"] == 2
            and report["production_transfer_qualified"] is False
        )
        export = {**options, "review_sha256": report["review_sha256"]}
        built_in = {k: val for k, val in options.items() if not k.startswith("prototype_")}
        built_in["prototype_source"] = "built-in"
        local = (await client.post(base + "/review", json=built_in)).raise_for_status().json()
        assert local["primitive_catalogue"] == "inline-primitives-62/1"
        assert "prototype_capture_id" not in local and "prototype_snapshot_sha256" not in local
        assert local["review_sha256"] != report["review_sha256"]
        stale = await client.post(
            base + "/export", json={**built_in, "review_sha256": report["review_sha256"]}
        )
        assert stale.status_code == 422
        local_file = (
            await client.post(
                base + "/export", json={**built_in, "review_sha256": local["review_sha256"]}
            )
        ).raise_for_status()
        assert sha(local_file.content) == local["compilation"]["candidate_sha256"]
        assert (
            await client.post(base + "/review", json={**options, **built_in})
        ).status_code == 422
        assert "identifier_counts" not in report
        counted = {**options, "include_identifier_counts": True}
        measured = (await client.post(base + "/review", json=counted)).raise_for_status().json()
        numbers = measured["identifier_counts"]
        assert numbers["removed"] == 0 and numbers["added"] > 0
        assert numbers["original"]["distinct"] + numbers["added"] == numbers["proposed"]["distinct"]
        assert measured["review_sha256"] != report["review_sha256"]
        same_file = await client.post(
            base + "/export", json={**counted, "review_sha256": measured["review_sha256"]}
        )
        assert (
            sha(same_file.raise_for_status().content) == report["compilation"]["candidate_sha256"]
        )
        for change in (
            {"include_identifier_counts": True},
            {"sampling": "clock-edge"},
            {"layout": "positioned-activities"},
            {"layout": "ordered-activities"},
            {"layout": "flat"},
            {"purpose": "observe"},
            {"first_instance": 30000},
            {"device": "device,5085"},
            {"snapshot_sha256": "c" * 64},
            {"prototype_sha256": "d" * 64},
        ):
            refused = await client.post(base + "/export", json={**export, **change})
            assert refused.status_code == 422, refused.text
            assert (
                "reviewed local draft" in refused.json()["detail"]
                or "exact target and verified captures" in refused.json()["detail"]
            )
        copied = await client.post(base + "/export", json=export)
        assert (
            copied.status_code == 200
            and copied.headers["content-type"] == "application/octet-stream"
        )
        assert sha(copied.content) == report["compilation"]["candidate_sha256"]
        positioned = {**options, "layout": "positioned-activities"}
        new_review = (
            (await client.post(base + "/review", json=positioned)).raise_for_status().json()
        )
        new_copy = await client.post(
            base + "/export", json={**positioned, "review_sha256": new_review["review_sha256"]}
        )
        assert new_copy.status_code == 200
        assert (
            sha(new_copy.content)
            == new_review["compilation"]["candidate_sha256"]
            != sha(copied.content)
        )
        edge_options = {**options, "sampling": "clock-edge"}
        edge = (await client.post(base + "/review", json=edge_options)).raise_for_status().json()
        assert edge["sampling"] == "clock-edge" and edge["review_sha256"] != report["review_sha256"]
        edge_file = await client.post(
            base + "/export", json={**edge_options, "review_sha256": edge["review_sha256"]}
        )
        assert edge_file.status_code == 200
        assert (
            sha(edge_file.content) == edge["compilation"]["candidate_sha256"] != sha(copied.content)
        )
        assert edge["compilation"]["new_avs"] == report["compilation"]["new_avs"]
        completed_options = {**options, "sampling": "completed-second"}
        changed = await client.post(
            base + "/export", json={**completed_options, "review_sha256": edge["review_sha256"]}
        )
        assert changed.status_code == 422
        completed = (
            (await client.post(base + "/review", json=completed_options)).raise_for_status().json()
        )
        assert completed["sampling"] == "completed-second"
        assert completed["review_sha256"] != edge["review_sha256"]
        assert not completed["production_transfer_qualified"]
        completed_file = await client.post(
            base + "/export",
            json={**completed_options, "review_sha256": completed["review_sha256"]},
        )
        assert completed_file.status_code == 200
        assert sha(completed_file.content) == completed["compilation"]["candidate_sha256"]
        assert sha(completed_file.content) != sha(edge_file.content)
        assert completed["compilation"]["new_avs"] == edge["compilation"]["new_avs"]
        assert (
            await client.post(base + "/review", json={**options, "purpose": "unknown"})
        ).status_code == 422
    assert peer.events == before
