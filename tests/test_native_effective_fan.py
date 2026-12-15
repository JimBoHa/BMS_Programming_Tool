"""Verify actual serialized fan permission wires, including external commands."""

from itertools import product

import pytest
from bms_tool.moi_identity import MoiIdentity
from bms_tool.native_effective_fan import verify_output_reader
from bms_tool.native_inline_primitives import catalogue
from bms_tool.native_inputs import raw_property
from bms_tool.native_parallel_sequence import (
    FollowerSequence,
    ParallelSequence,
    VariableSpeedSequence,
    ZoneStateSequence,
    compare_pair,
    compile_parallel,
)

from .test_native_parallel_follower import MASTER, follower
from .test_native_parallel_reheat import FIRST, fan_permit, sample
from .test_native_parallel_speed import speed_source
from .test_native_parallel_zone import zone_source

FAMILIES = [
    (sample, ParallelSequence, {}),
    (zone_source, ZoneStateSequence, {"zone_state": True}),
    (follower, FollowerSequence, {"master_instance": MASTER}),
    (speed_source, VariableSpeedSequence, {"variable_speed": True}),
]


@pytest.mark.parametrize(("source", "cls", "options"), FAMILIES)
def test_effective_output_is_in_series_with_request_and_current(source, cls, options):
    files = source()
    args = (files, catalogue(files[3]), FIRST)
    compiler = cls(*args, MASTER) if cls is FollowerSequence else cls(*args)
    compiler.check_fan_output = True
    names, permit = fan_permit(compiler)
    signals = compiler.fan_signals
    variable = cls is VariableSpeedSequence
    outputs = (
        [None, -1, 0, 0.01, 1, 100, 101, float("nan"), float("inf")]
        if variable
        else [None, 0, 1, 2]
    )
    automatic = list(product([0, 1], [0, 1], [0, 20])) if variable else [(0, 0, 0), (1, 0, 0)]
    for (call, previous, speed), output, current, primary, thermal in product(
        automatic, outputs, [None, 0, 1, 2], [True, False], [True, False]
    ):
        values = {
            signals["fan_request"]: call,
            signals["fan_proof"]: current,
            (names["Effective fan output"], 8000): output,
            (names["Inline proven average airflow"], 85): primary,
            (names["Inline complete timed history"], 85): True,
            (names["Inline valid discharge permit"], 85): thermal,
            (names["Fan request out of service"], 8000): False,
            (names["Fan status out of service"], 8000): False,
        }
        if variable:
            values[signals["previous_request"]] = previous
            values[signals["fan_speed"]] = speed
        requested = bool(call or previous or speed)
        valid = (output is not None and 0 <= output <= 100) if variable else output in (0, 1)
        expect = (
            thermal
            and valid
            and (
                (requested and output > 0 and current == 1)
                or (not requested and output == 0 and current == 0 and primary)
            )
        )
        assert permit(values) is expect
        if expect:
            for key, v in (
                ("Inline complete timed history", False),
                ("Fan request out of service", True),
                ("Fan status out of service", True),
            ):
                assert not permit(
                    {**values, (names[key], 85 if key.startswith("Inline") else 8000): v}
                )


def test_an_override_cannot_open_the_primary_air_branch():
    files = sample()
    for enabled in (False, True):
        compiler = ParallelSequence(files, catalogue(files[3]), FIRST)
        compiler.check_fan_output = enabled
        names, permit = fan_permit(compiler)
        values = {
            compiler.fan_signals["fan_request"]: 0,
            compiler.fan_signals["fan_proof"]: 0,
            (names["Inline proven average airflow"], 85): True,
            (names["Inline complete timed history"], 85): True,
            (names["Inline valid discharge permit"], 85): True,
            (names["Fan request out of service"], 8000): False,
            (names["Fan status out of service"], 8000): False,
        }
        if enabled:
            values[names["Effective fan output"], 8000] = 1
        else:
            assert "Effective fan output" not in names
        # Without this optional reader, the automatic call and contact both
        # look idle even though a supervisor has commanded the fan on.
        assert permit(values) is (not enabled)


@pytest.mark.parametrize(("source", "cls", "options"), FAMILIES)
def test_reader_observes_the_original_output_and_never_rewires_it(source, cls, options):
    files = source()
    tuning = {**options, "check_fan_output": True, "low_gain": True}
    observe, report = compile_parallel(files, FIRST, purpose="observe", **tuning)
    control, description = compile_parallel(files, FIRST, purpose="control", **tuning)
    check = compare_pair(files, observe, control, **tuning)
    assert check["changed_connections"] == 1 and check["destination"] == "HTG-O"
    assert check["fan_wiring_unchanged"] is True
    assert not description["production_transfer_qualified"]
    assert not description["controller_queries"] and not description["physical_proof_verified"]
    assert description["effective_fan_output"] == report["effective_fan_output"]
    src = report["effective_fan_output"]
    assert src["object"] == (
        "analog-output,813" if cls is VariableSpeedSequence else "binary-output,813"
    )
    assert src["property"] == 85 and src["field_verified"] is False
    for raw, summary in ((observe, report), (control, description)):
        image = MoiIdentity(raw)
        graph = summary["compilation"]
        assert graph["activity_layout"]["flattened_schedule_verified"] is True
        assert graph["points"]["fan_command"] == src["object"]
        root = image.reader.diagram(graph["root_ref"], retained_activity_refs=True)
        blocks = {v["index"]: v for v in root["blocks"]}
        index = verify_output_reader(image, blocks, graph)
        assert blocks[index]["object"] == src["reader"]
        item = image.reader.records[blocks[index]["ref"]]
        read = image.reader.scalar
        assert read(item, 3670) == (89 if cls is VariableSpeedSequence else 90)
        assert read(item, 3579) == (0 if cls is VariableSpeedSequence else 10)
        (command,) = [r for r in image.records if read(r, 75) == src["object"]]
        assert read(command, 32527).encode() in raw_property(image, item, 3399)
        for alternate in ("fan_status", "valve", "damper"):
            bad = {
                **graph,
                "points": {**graph["points"], "fan_command": graph["points"][alternate]},
            }
            with pytest.raises(ValueError):
                verify_output_reader(image, blocks, bad)
        with pytest.raises(ValueError):
            verify_output_reader(
                image,
                blocks,
                {**graph, "runtime": {**graph["runtime"], "fan_output_reader": src["object"]}},
            )


def test_output_reader_binds_both_cli_review_and_local_copy(tmp_path, monkeypatch, capsys):
    import json
    import sys

    from bms_tool.__main__ import main

    files = sample()
    argv = ["bms-tool", "parallel-reheat-draft", "--first-instance", str(FIRST)]
    for key, n in (("application", 3), ("static", 11), ("dynamic", 12)):
        path = tmp_path / f"input-{n}"
        path.write_bytes(files[n])
        argv.extend(["--" + key, str(path)])

    def invoke(*args):
        monkeypatch.setattr(sys, "argv", [*argv, *args])
        main()
        return json.loads(capsys.readouterr().out)

    old = invoke()
    assert "effective_fan_output" not in old
    new = invoke("--check-fan-output")
    assert new["effective_fan_output"]["object"] == "binary-output,813"
    assert new["review_sha256"] != old["review_sha256"]
    out = tmp_path / "reviewed.moi"
    args = ["--output", str(out), "--review-sha256"]
    with pytest.raises(ValueError, match="Review"):
        invoke("--check-fan-output", *args, old["review_sha256"])
    with pytest.raises(ValueError, match="Review"):
        invoke(*args, new["review_sha256"])
    assert not out.exists()
    copied = invoke("--check-fan-output", *args, new["review_sha256"])
    assert copied["local_copy_written"]
    assert (
        out.read_bytes()
        == compile_parallel(files, FIRST, purpose="observe", check_fan_output=True)[0]
    )
    with pytest.raises(SystemExit) as exc:
        invoke("--check-fan-output", "--inspect-inputs")
    assert exc.value.code == 2 and "--inspect-inputs" in capsys.readouterr().err


def test_reader_option_is_strict_and_a_pair_needs_the_reviewed_mode():
    files = sample()
    for value in (1, None, "true", {}):
        with pytest.raises(ValueError):
            compile_parallel(files, FIRST, purpose="observe", check_fan_output=value)
    old, prior = compile_parallel(files, FIRST, purpose="control")
    assert "effective_fan_output" not in prior
    assert (old, prior) == compile_parallel(files, FIRST, purpose="control", check_fan_output=False)
    a, _ = compile_parallel(files, FIRST, purpose="observe", check_fan_output=True)
    b, _ = compile_parallel(files, FIRST, purpose="control", check_fan_output=True)
    with pytest.raises(ValueError):
        compare_pair(files, a, b)
    with pytest.raises(ValueError):
        compare_pair(files, a, old, check_fan_output=True)
