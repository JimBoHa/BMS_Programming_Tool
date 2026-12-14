"""Read the authored activity drawings back independently of the response formulas."""

from copy import deepcopy

import pytest
from bms_tool import native_inline_draft as draft
from bms_tool import native_inline_grouped_readback as review
from bms_tool import native_inline_grouped_valve as valve
from bms_tool import native_inline_valve_observation as running
from bms_tool.moi_identity import MoiIdentity
from bms_tool.native_discharge_response import EARLY, LOW_GAIN, STANDARD, choice, response_for
from bms_tool.native_parallel_sequence import compare_pair, compile_parallel

from .test_native_inline_floating import floating_source
from .test_native_inline_grouped import FIRST, joined
from .test_native_inline_grouped_readback import control, limits
from .test_native_inline_valve_observation import commands
from .test_native_parallel_reheat import sample


def inline(files, purpose, **options):
    return draft.compile_draft(
        files, None, FIRST, purpose, "ordered-activities", "alternating-pulses", **options
    )


def verify_graph(payload, report):
    graph = report["compilation"]
    assert graph["discharge_response"] == {
        "profile": "early-taper/1",
        "throttle_band_f": 40,
        "max_opening_per_tick_pct": 0.125,
        "reset_margin_f": 5,
    }
    assert graph["new_avs"]["MAX-DA-T"]["default"] == 125
    assert graph["new_avs"]["VLV-LOCKOUT-CFM"]["default"] == 30
    assert graph["activity_layout"]["flattened_schedule_verified"]
    obj = MoiIdentity(payload)
    labels = [obj.reader.scalar(r, 2390) for r in obj.records if 2390 in r["properties"]]
    for name in (
        "Inline forty degree throttle band",
        "Inline even valve gradual allowance",
        "Inline odd valve gradual allowance",
    ):
        assert labels.count(name) == 1
    assert "Inline ten degree throttle band" not in labels
    assert not graph["field_execution_verified"]
    return len(obj.records)


@pytest.mark.parametrize("model", ["FX-PCV1630-0", "MS-VMA1630-0"])
def test_inline_taper_retains_existing_review_and_destinations(model):
    files = joined(model)
    legacy, old_report = inline(files, "observe")
    assert "discharge_response" not in old_report["compilation"]
    assert inline(files, "observe", early_taper=False) == (legacy, old_report)
    observed, report = inline(files, "observe", early_taper=True)
    assert verify_graph(observed, report) == len(MoiIdentity(legacy).records)
    assert observed != legacy
    active, connected = inline(files, "control", early_taper=True)
    verify_graph(active, connected)
    graph = connected["compilation"]
    output, proof = valve.connect({**files, 3: observed}, observed, active, graph)
    assert len(proof["connections"]) == 2
    assert MoiIdentity(output).data == MoiIdentity(active).data
    with pytest.raises(ValueError):
        valve.connect({**files, 3: legacy}, legacy, active, graph)


@pytest.mark.parametrize("model", ["FX-PCV1630-0", "MS-VMA1630-0"])
def test_parallel_taper_retains_proof_and_one_output_edge(model):
    files = sample(model)
    old, _ = compile_parallel(files, FIRST, purpose="observe")
    observed, report = compile_parallel(files, FIRST, purpose="observe", early_taper=True)
    active, connected = compile_parallel(files, FIRST, purpose="control", early_taper=True)
    assert (
        verify_graph(observed, report)
        == verify_graph(active, connected)
        == len(MoiIdentity(old).records)
    )
    assert len(connected["compilation"]["fan_converters"]) == 6
    pair = compare_pair(files, observed, active, early_taper=True)
    assert pair["destination"] == "HTG-O" and pair["changed_connections"] == 1
    assert pair["fan_wiring_unchanged"]
    with pytest.raises(ValueError):
        compare_pair(files, observed, active)
    with pytest.raises(ValueError):
        compare_pair(files, old, active, early_taper=True)


@pytest.mark.parametrize("sampling", ["completed-second", "guarded-second"])
def test_early_taper_preserves_other_qualified_airflow_methods(sampling):
    files = joined()
    opts = (files, None, FIRST, "observe", "ordered-activities", sampling)
    old, reference = draft.compile_draft(*opts)
    updated, report = draft.compile_draft(*opts, early_taper=True)
    assert report["sampling"] == sampling
    assert verify_graph(updated, report) == len(MoiIdentity(old).records)
    assert report["compilation"]["runtime"] == reference["compilation"]["runtime"]


def test_early_taper_excludes_floating_and_unmatched_layouts():
    with pytest.raises(ValueError, match="proportional"):
        inline(floating_source(), "observe", early_taper=True)
    with pytest.raises(ValueError, match="alternating pulses"):
        draft.compile_draft(joined(), None, FIRST, "observe", "flat", early_taper=True)


@pytest.mark.parametrize("model", ["FX-PCV1630-0", "MS-VMA1630-0"])
@pytest.mark.parametrize("sampling", ["completed-second", "guarded-second", "alternating-pulses"])
def test_low_gain_reuses_airflow_wires_and_changes_only_the_permitted_fields(model, sampling):
    from bms_tool.native_valve_response_change import delta

    files = joined(model)
    args = (files, None, FIRST, "control", "ordered-activities", sampling)
    installed, previous = draft.compile_draft(*args)
    result, report = draft.compile_draft(*args, low_gain=True)
    graph = report["compilation"]
    assert graph["discharge_response"] == {
        "profile": "low-gain/1",
        "throttle_band_f": 125,
        "max_opening_per_tick_pct": 0.125,
        "reset_margin_f": 5,
    }
    for key in ("points", "runtime", "control_edges", "new_avs", "valve_wiring"):
        assert graph[key] == previous["compilation"][key]
    assert graph["new_avs"]["MAX-DA-T"]["default"] == 125
    assert graph["new_avs"]["VLV-LOCKOUT-CFM"]["default"] == 30
    assert graph["activity_layout"]["flattened_schedule_verified"]
    changes = delta(MoiIdentity(installed), MoiIdentity(result))
    assert len(changes) == 7
    assert sorted(x["proposed"] for x in changes.values() if x["property"] == 3113) == [
        0.125,
        0.125,
        0.800000011920929,
        5,
    ]
    names = {x["proposed"] for x in changes.values() if x["property"] == 2390}
    assert names == {
        "Inline low gain throttle band",
        "Inline even valve gradual allowance",
        "Inline odd valve gradual allowance",
    }
    assert response_for(graph) == LOW_GAIN
    assert response_for(previous["compilation"]) == STANDARD


def test_low_gain_is_exclusive_and_rejects_floating_or_arbitrary_tuning():
    assert choice() == STANDARD and choice(True) == EARLY
    assert [LOW_GAIN.cap(t) for t in (-5, 0, 10, 20, 65, 125, 200)] == pytest.approx(
        [0, 0, 8, 16, 52, 100, 100]
    )
    with pytest.raises(ValueError, match="only one"):
        inline(joined(), "control", early_taper=True, low_gain=True)
    with pytest.raises(ValueError, match="only one"):
        compile_parallel(sample(), FIRST, purpose="observe", early_taper=True, low_gain=True)
    with pytest.raises(ValueError, match="proportional"):
        inline(floating_source(), "control", low_gain=True)
    with pytest.raises(ValueError, match="ordered"):
        draft.compile_draft(joined(), None, FIRST, "control", "flat", low_gain=True)
    bad = LOW_GAIN.fields()
    bad["discharge_response"]["throttle_band_f"] = 40
    with pytest.raises(ValueError, match="changed discharge"):
        response_for(bad)


@pytest.mark.parametrize("parallel", [False, True], ids=["inline", "parallel"])
def test_low_gain_cli_binds_the_choice_to_a_local_file(parallel, tmp_path, monkeypatch, capsys):
    import json
    import sys

    from bms_tool.__main__ import main

    files = sample() if parallel else joined()
    kind = "parallel" if parallel else "inline"
    argv = ["bms-tool", kind + "-reheat-draft", "--first-instance", str(FIRST)]
    if not parallel:
        argv.extend(["--built-in-blocks", "--sampling", "alternating-pulses"])
    for name, key in (("application", 3), ("static", 11), ("dynamic", 12)):
        path = tmp_path / name
        path.write_bytes(files[key])
        argv.extend(["--" + name, str(path)])
    monkeypatch.setattr(sys, "argv", [*argv, "--low-gain", "--early-taper"])
    with pytest.raises(SystemExit) as failure:
        main()
    assert failure.value.code == 2
    assert "--low-gain" in capsys.readouterr().err
    monkeypatch.setattr(sys, "argv", [*argv, "--low-gain"])
    main()
    review = json.loads(capsys.readouterr().out)
    assert not review["local_copy_written"]
    assert response_for(review["compilation"]) == LOW_GAIN
    out = tmp_path / "local.moi"
    save = [*argv, "--output", str(out), "--review-sha256", review["review_sha256"]]
    monkeypatch.setattr(sys, "argv", [*save, "--early-taper"])
    with pytest.raises(ValueError, match="Review"):
        main()
    assert not out.exists()
    monkeypatch.setattr(sys, "argv", [*save, "--low-gain"])
    main()
    assert json.loads(capsys.readouterr().out)["local_copy_written"]
    assert not MoiIdentity(out.read_bytes()).reader.errors


def test_low_gain_readback_refuses_outputs_accepted_by_early_taper():
    rows = control()
    for row in rows:
        elapsed = int(row["requested"]) - 11
        row["proposed_valve"] = (
            min(max(0, elapsed / 8), max(0, 0.8 * (125 - row["duct"]))) if row["permit"] else 0
        )
    check = review.assessment(LOW_GAIN.fields())
    assert check(rows, limits(0))["status"] == "matched"
    high = deepcopy(rows)
    high[70].update(duct=124.5, proposed_valve=1)
    assert check(high, limits(0))["errors"]["above_allowed"]
    assert 1 < EARLY.cap(0.5)
    assert "above_allowed" not in review.assessment(EARLY.fields())(high, limits(0))["errors"]


def test_slow_response_has_an_independent_output_check():
    assert [EARLY.cap(x) for x in (-1, 0, 2, 10, 20, 40, 50)] == [0, 0, 5, 25, 50, 100, 100]
    rows = control()
    for r in rows:
        elapsed = int(r["requested"]) - 11
        r["proposed_valve"] = max(0, elapsed / 8) if r["permit"] else 0
    check = review.assessment(EARLY.fields())
    assert check(rows, limits(0))["status"] == "matched"
    fast = deepcopy(rows)
    fast[26]["proposed_valve"] = 0.75
    assert check(fast, limits(0))["errors"]["opening_rate"]
    capped = deepcopy(rows)
    capped[70].update(duct=124.5, proposed_valve=3)
    assert check(capped, limits(0))["errors"]["above_allowed"]
    too_soon = deepcopy(rows)
    too_soon[-1].update(duct=122, permit=True, proposed_valve=0.125)
    assert check(too_soon, limits(0))["errors"]["premature_recovery"]
    changed = EARLY.fields()
    changed["discharge_response"]["reset_margin_f"] = 0
    with pytest.raises(ValueError, match="changed discharge response"):
        response_for(changed)


def test_overheating_is_reported_even_if_command_fully_matches():
    rows = commands()
    verdict = running.compare(rows, limits(0), [])
    assert verdict["status"] == "matched"
    observed = verdict["discharge_observation"]
    assert observed["status"] == "above-limit"
    assert observed["peak_f"] == 126 and observed["maximum_excess_f"] == 1
    assert observed["zero_command_above_limit"] == len(observed["above_limit_indices"]) > 0
    assert not observed["physical_position_verified"]
    assert running.discharge_observation([])["status"] == "inconclusive"
    assert running.discharge_observation(rows[:8])["status"] == "no-opening-observed"
    assert running.discharge_observation(rows[:64])["status"] == "within-limit-while-sampled"
    changing = {**rows[-1], "closing_clock": 1}
    assert running.discharge_observation([rows[40], changing])["status"] == "inconclusive"
