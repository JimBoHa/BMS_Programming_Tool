"""Offline controller drafts can reuse their own physical graph and built-in block definitions."""

import json
import sys

import pytest
from bms_tool.__main__ import main
from bms_tool.moi_identity import MoiIdentity, seal, sha
from bms_tool.native_inline_draft import RetainedDraft, compile_draft
from bms_tool.native_inline_primitives import VERSION, catalogue, supports
from bms_tool.native_inline_sequence import SPECS, parts, released_prototype

from .test_native_inline_activity_drawing import drawing_source


@pytest.mark.parametrize("model", ["MS-VMA1630-0", "FX-PCV1630-0"])
def test_local_catalogue_supplies_every_typed_block_and_keeps_device_identity(model):
    files = drawing_source(model=model, root_layout=True)
    library = catalogue(files[3])
    assert library == catalogue(files[3])
    doc, children = parts(library)
    assert not doc.reader.errors and doc.summary()["model"] == model
    for name, (_, _, _, ports) in SPECS.items():
        _, record, pins = released_prototype(name, [(doc, children)])
        assert doc.reader.scalar(record, 32527) == "library/" + name
        assert {k: v["class_id"] for k, v in pins.items()} == ports

    reviews = []
    for purpose in ("observe", "control"):
        candidate, review = compile_draft(
            files, None, 200, purpose, "ordered-activities", "clock-edge"
        )
        new = MoiIdentity(candidate)
        assert new.instance == doc.instance and not new.reader.errors
        assert not any(
            (new.reader.scalar(r, 32527) or "").startswith("library/") for r in new.records
        )
        assert review["primitive_catalogue"] == VERSION
        assert review["controller_queries"] is review["production_transfer_qualified"] is False
        assert review["compilation"]["old_wires_replaced"] == (0 if purpose == "observe" else 2)
        assert review["compilation"]["activity_layout"]["flattened_schedule_verified"]
        reviews.append(seal(review))
    assert reviews[0] != reviews[1]


def test_source_selection_requires_one_verified_origin():
    assert supports(
        {"vendor-identifier": 5, "firmware-revision": "6.2.2.6", "model-name": "MS-VMA1630-0"}
    )
    assert not supports(
        {"vendor-identifier": 5, "firmware-revision": "new", "model-name": "MS-VMA1630-0"}
    )
    for source, donor, digest in [
        ("capture", None, None),
        ("capture", "a", None),
        ("built-in", "a", "b"),
    ]:
        choice = RetainedDraft.model_construct(
            prototype_source=source, prototype_capture_id=donor, prototype_sha256=digest
        )
        with pytest.raises(ValueError, match="both fields"):
            choice.source_fields()


def test_cli_reviews_and_saves_from_one_archive(tmp_path, monkeypatch, capsys):
    files = drawing_source(root_layout=True)
    arguments = ["bms-tool", "inline-reheat-draft", "--built-in-blocks", "--first-instance", "200"]
    for key, name in ((3, "application"), (11, "static"), (12, "dynamic")):
        path = tmp_path / name
        path.write_bytes(files[key])
        arguments.extend(["--" + name, str(path)])
    monkeypatch.setattr(sys, "argv", arguments)
    main()
    review = json.loads(capsys.readouterr().out)
    assert review["primitive_catalogue"] == VERSION and not review["local_copy_written"]
    output = tmp_path / "inline.moi"
    monkeypatch.setattr(
        sys,
        "argv",
        [*arguments, "--review-sha256", review["review_sha256"], "--output", str(output)],
    )
    main()
    assert json.loads(capsys.readouterr().out)["local_copy_written"]
    assert sha(output.read_bytes()) == review["compilation"]["candidate_sha256"]
