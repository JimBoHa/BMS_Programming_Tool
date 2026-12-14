"""Ensure stored field variants survive complete reheat draft and review workflows."""

import json
import sys
from struct import pack

import pytest
from bacpypes3.primitivedata import CharacterString
from bms_tool.__main__ import main
from bms_tool.moi_identity import MoiIdentity, sha
from bms_tool.native_parallel_sequence import compare_pair, compile_parallel
from bms_tool.native_snapshot_restore import merged, records, value_bytes

from .test_controller_application import encoded
from .test_native_parallel_follower import MASTER, follower
from .test_native_parallel_reheat import FIRST, sample
from .test_native_parallel_speed import speed_source
from .test_native_parallel_zone import zone_source


def saved_rows(point="Measured air", mask=b"\x00\x01", room="East"):
    def row(kind, number, prop, cid, flags, storage, value):
        body = pack(">IHBBH", (kind << 22) | number, prop, flags, storage, cid)
        body += b"\x1e" + value + b"\x1f\x00\x00"
        return pack(">H", len(body) + 4) + body + b"\x00\x00"

    def text(value):
        return encoded(CharacterString(value))

    return [
        row(2, 13, 28, 527, 0x0F, 7, text("Old label")),
        row(2, 13, 28, 527, 0x4F, 7, text(point)),
        row(1, 17, 721, 251, 0x0F, 8, b"\x83\x00\x80\x00"),
        row(1, 17, 721, 251, 0x4F, 8, b"\x83\x00" + mask),
        row(8, 5136, 58, 194, 0x4F, 7, text(room)),
    ]


@pytest.mark.parametrize(
    "make,options",
    [
        (sample, {}),
        (speed_source, {"variable_speed": True}),
        (zone_source, {"zone_state": True}),
        (follower, {"master_instance": MASTER}),
    ],
)
def test_complete_draft_uses_active_parameters_and_preserves_original_inputs(make, options):
    files = make()
    entries = saved_rows()
    files[11] += b"".join(entries)
    original = files.copy()
    _, effective, _, report, _ = merged(files)
    assert {r["directory_sha256"] for r in report["retained_runtime_parameters"]} == {
        sha(entries[0]),
        sha(entries[2]),
    }
    observed, proof = compile_parallel(files, FIRST, purpose="observe", **options)
    control, review = compile_parallel(files, FIRST, purpose="control", **options)
    for metadata in (proof, review):
        assert metadata["inputs_sha256"] == {str(k): sha(v) for k, v in original.items()}
        assert metadata["parameter_qualification"]["qualified_fields"] == 3
        assert not metadata["production_transfer_qualified"]
        assert not metadata["controller_queries"]
    for app in (effective, MoiIdentity(observed), MoiIdentity(control)):
        objects = records(app)
        assert app.reader.scalar(objects[(527 << 22) | 13], 28) == "Measured air"
        assert app.reader.scalar(objects[(194 << 22) | 5136], 58) == "East"
        assert value_bytes(app, objects[(251 << 22) | 17], 721) == b"\x83\x00\x00\x01\x2f"
    assert files == original
    delta = compare_pair(files, observed, control, **options)
    assert delta["changed_connections"] == 1
    assert delta["fan_wiring_unchanged"] and delta["destination"] == "HTG-O"


@pytest.mark.parametrize(
    "order",
    [
        (0, 2, 3, 1, 4),
        (1, 0, 2, 3, 4),
        (0, 1, 2, 4),
        (0, 1, 2, 3, 3, 4),
        (0, 1, 3, 2, 4),
        (0, 1, 4, 2),
    ],
)
def test_unresolved_history_blocks_the_draft(order):
    files = zone_source()
    entries = saved_rows()
    files[11] += b"".join(entries[i] for i in order)
    with pytest.raises(ValueError):
        compile_parallel(files, FIRST, purpose="control", zone_state=True)


@pytest.mark.parametrize("change", ["description", "mask", "location", "retired"])
def test_saved_directory_changes_invalidate_the_local_copy_review(
    change, monkeypatch, capsys, tmp_path
):
    files = zone_source()
    entries = saved_rows()
    args = [
        "bms-tool",
        "parallel-reheat-draft",
        "--zone-state",
        "--purpose",
        "control",
        "--first-instance",
        str(FIRST),
    ]
    for name, n in (("application", 3), ("static", 11), ("dynamic", 12)):
        path = tmp_path / name
        path.write_bytes(files[n])
        args += ["--" + name, str(path)]
    static = tmp_path / "static"
    static.write_bytes(files[11] + b"".join(entries))
    monkeypatch.setattr(sys, "argv", args)
    main()
    original = json.loads(capsys.readouterr().out)
    changed = {
        "description": saved_rows(point="Air rate"),
        "mask": saved_rows(mask=b"\x00\x04"),
        "location": saved_rows(room="West"),
        "retired": [entries[0].replace(b"Old label", b"Old value"), *entries[1:]],
    }[change]
    static.write_bytes(files[11] + b"".join(changed))
    main()
    current = json.loads(capsys.readouterr().out)
    assert current["review_sha256"] != original["review_sha256"]
    out = tmp_path / "copy.moi"
    write = [*args, "--output", str(out), "--review-sha256"]
    monkeypatch.setattr(sys, "argv", [*write, original["review_sha256"]])
    with pytest.raises(ValueError, match="Review the current files"):
        main()
    assert not out.exists()
    monkeypatch.setattr(sys, "argv", [*write, current["review_sha256"]])
    main()
    assert out.is_file() and not MoiIdentity(out.read_bytes()).reader.errors
    assert static.read_bytes() == files[11] + b"".join(changed)
