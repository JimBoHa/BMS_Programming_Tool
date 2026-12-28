"""Evaluate the gate in exported native blocks and independently test its witness."""

from itertools import product

import pytest
from bacpypes3.primitivedata import CharacterString
from bms_tool.moi_identity import MoiIdentity
from bms_tool.native_heat_proof import _Zone, pair
from bms_tool.native_inline_grouped_readback import compare_control, selected_proof
from bms_tool.native_inline_primitives import catalogue
from bms_tool.native_inputs import archive, encoded, replace_properties
from bms_tool.native_parallel_sequence import ParallelSequence

from .test_native_inline_grouped_readback import control, limits
from .test_native_parallel_reheat import FIRST, fan_permit, sample
from .test_native_parallel_zone import zone_source
from .test_native_reheat_60 import source


def no_contact(*, model="MS-VMA1630-0"):
    files = zone_source(model=model)
    app = MoiIdentity(files[3])
    pieces = []
    for row in app.records:
        if row["class_id"] == 242:
            continue
        if app.reader.scalar(row, 2390) == "SF-S":
            pieces.append(replace_properties(app, row, {2390: encoded(CharacterString("Spare"))}))
        else:
            pieces.append(app.data[row["offset"] : row["end_offset"]])
    return {**files, 3: archive(app, pieces)}


@pytest.mark.parametrize("mode", ["fan-status", "fan-command"])
def test_only_selected_input_can_permit_heat(mode):
    contact = mode == "fan-status"
    files = sample() if contact else no_contact()

    class Drawing(ParallelSequence if contact else _Zone):
        heat_proof = mode
        native_release = 62

    compiler = Drawing(files, catalogue(files[3]), FIRST)
    names, permit = fan_permit(compiler)
    for fan, primary, thermal, auto, ready, service in product(
        [0, 1, 2, None], [False, True], [False, True], [0, 1], [False, True], [True, False, None]
    ):
        signal = (
            compiler.fan_signals["fan_proof"] if contact else (names["Effective fan output"], 8000)
        )
        values = {
            signal: fan,
            compiler.fan_signals["fan_request"]: auto,
            (names["Inline proven average airflow"], 85): primary,
            (names["Inline complete timed history"], 85): ready,
            (names["Inline valid discharge permit"], 85): thermal,
            (names["Fan proof out of service"], 8000): service,
        }
        assert permit(values) == (ready and fan == 1 and thermal and service is False)


@pytest.mark.parametrize("mode", ["fan-status", "fan-command", "inline-flow"])
def test_controller_comparison_never_uses_primary_as_a_fan_bypass(mode):
    rows = control()
    for r in rows:
        r.update(permit=False, proposed_valve=0.0, mean=30.0 if mode == "inline-flow" else 950.0)
        if mode == "fan-status":
            r.update(fan_contact=False, fan_proven=False)
        if mode == "fan-command":
            r.update(fan_command=False, fan_requested=False)
    signals = set(rows[0]) - {"requested", "received"}
    assert compare_control(rows, signals, heat_proof=mode)["status"] == "matched"
    rows[33]["permit"] = True
    assert compare_control(rows, signals, heat_proof=mode)["errors"]["unsafe_permission"] == 1
    if mode == "inline-flow":
        assert not selected_proof(dict(limits(1), mean=30), "inline-flow")
        assert selected_proof(dict(limits(1), mean=30.01), "inline-flow")
    else:
        with pytest.raises(ValueError, match="physical"):
            compare_control(rows, signals, heat_proof="inline-flow")


@pytest.mark.parametrize(
    "mode,zone,build",
    [
        ("fan-status", True, lambda: source(True)),
        ("fan-status", False, sample),
        ("fan-command", True, no_contact),
        ("inline-flow", False, lambda: source(False)),
    ],
)
def test_pair_binding(mode, zone, build):
    observed, controlled, report = pair(build(), FIRST, mode=mode, zone=zone)
    assert observed != controlled
    assert report["observation"]["old_wires_replaced"] == 0
    assert report["control"]["old_wires_replaced"] == (2 if mode == "inline-flow" else 1)
    assert report["observation_readback"]["signals"]["heat_proof"] == mode
    assert not report["production_transfer_qualified"]


def test_broken_or_missing_fan_signal_cannot_trigger_an_automatic_fallback():
    with pytest.raises(ValueError, match="independent fan contact"):
        pair(zone_source(), FIRST, mode="fan-command", zone=True)
    with pytest.raises(ValueError, match="SF-S"):
        pair(no_contact(), FIRST, mode="fan-status", zone=True)


@pytest.mark.parametrize("mode", ["fan-status", "fan-command", "inline-flow"])
def test_explicit_cli_review_and_reopen(tmp_path, monkeypatch, capsys, mode):
    import json
    import sys

    from bms_tool.__main__ import main
    from bms_tool.moi_identity import sha

    inline = mode == "inline-flow"
    files = no_contact() if mode == "fan-command" else source(not inline)
    args = [
        "bms-tool",
        "inline-reheat-draft" if inline else "parallel-reheat-draft",
        "--heat-proof",
        mode,
        "--first-instance",
        str(FIRST),
        "--purpose",
        "control",
    ]
    args += (
        ["--built-in-blocks", "--sampling", "alternating-pulses"] if inline else ["--zone-state"]
    )
    for kind, num in [("application", 3), ("static", 11), ("dynamic", 12)]:
        p = tmp_path / kind
        p.write_bytes(files[num])
        args += ["--" + kind, str(p)]
    monkeypatch.setattr(sys, "argv", args)
    main()
    report = json.loads(capsys.readouterr().out)
    assert report["control"]["heat_proof"] == mode and not report["local_copy_written"]
    out = tmp_path / "out.moi"
    monkeypatch.setattr(
        sys, "argv", args + ["--output", str(out), "--review-sha256", report["review_sha256"]]
    )
    main()
    assert sha(out.read_bytes()) == report["output_sha256"]
    assert not MoiIdentity(out.read_bytes()).reader.errors
    assert json.loads(capsys.readouterr().out)["local_copy_written"]
