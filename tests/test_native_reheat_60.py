"""Synthetic 60/60 drawings. No controller operations."""

from types import SimpleNamespace

import pytest
from bacpypes3.primitivedata import CharacterString, Enumerated, ObjectIdentifier, Real, Unsigned
from bms_tool.moi_identity import MoiIdentity
from bms_tool.native_inline_draft import local_draft
from bms_tool.native_inline_primitives import catalogue, supports
from bms_tool.native_inputs import archive, encoded, replace_properties
from bms_tool.native_reheat_60 import draft

from .test_native_inline_activity_drawing import drawing_source
from .test_native_inline_floating import floating_source
from .test_native_parallel_inputs import wired
from .test_native_parallel_reheat import FIRST, local_reference
from .test_native_parallel_zone import zone_source


def source(parallel, *, missing=False, model="FX-PCV1630-0", stroke=77, driver=690):
    files = wired(zone_source() if parallel else drawing_source(), version=60, missing=missing)
    app = MoiIdentity(files[3])
    start = 2 if parallel else 1
    floating = MoiIdentity(
        floating_source(
            overrides={
                31: CharacterString(f"BO OUT{start},BO OUT{start + 1}"),
                519: Unsigned(start),
                990: Unsigned(start),
                991: Unsigned(start + 1),
                3478: Real(stroke),
            }
        )[3]
    )
    (valve,) = [
        r
        for r in floating.records
        if r["class_id"] == 251 and floating.reader.scalar(r, 2390) == "HTG-O"
    ]
    rows = []
    for row in app.records:
        name = app.reader.scalar(row, 2390)
        if row is app.root:
            rows.append(replace_properties(app, row, {70: encoded(CharacterString(model))}))
        elif row["class_id"] == 612:
            rows.append(replace_properties(app, row, {75: encoded(ObjectIdentifier((612, 81)))}))
        elif row["class_id"] == 241:
            rows.append(floating.data[valve["offset"] : valve["end_offset"]])
        elif row["class_id"] == 555 and name == "HTG-O":
            rows.append(
                replace_properties(
                    app,
                    row,
                    {3672: local_reference("controller/valve"), 3670: encoded(Enumerated(driver))},
                )
            )
        else:
            rows.append(app.data[row["offset"] : row["end_offset"]])
    return {**files, 3: archive(app, rows)}


def opts(parallel):
    return SimpleNamespace(
        command="parallel-reheat-draft" if parallel else "inline-reheat-draft",
        sampling="alternating-pulses",
        purpose="control",
        first_instance=FIRST,
        zone_state=parallel,
        prototype=None,
        layout="ordered-activities",
        output=None,
    )


@pytest.mark.parametrize("parallel", [True, False])
def test_floating_drafts_preserve_the_actuator_and_version(parallel):
    files, options = source(parallel), opts(parallel)
    for purpose in ("observe", "control"):
        options.purpose = purpose
        data, report = draft(files, options, options.layout)
        graph = report["compilation"]
        assert graph["format"] == {"acs": 60, "dmcs": 60}
        assert graph["valve_wiring"]["floating_valve"] == {
            "terminals": [2, 3] if parallel else [1, 2],
            "stroke_seconds": 77,
        }
        assert graph["new_avs"]["MAX-DA-T"]["default"] == 125
        assert graph["new_avs"]["VLV-LOCKOUT-CFM"]["default"] == 30
        assert graph["old_wires_replaced"] == (0 if purpose == "observe" else 1 if parallel else 2)
        assert graph["field_execution_verified"] is report["production_transfer_qualified"] is False
        assert not MoiIdentity(data).reader.errors
    with pytest.raises(ValueError):
        catalogue(files[3])
    assert not supports(
        {"model-name": "FX-PCV1630-0", "vendor-identifier": 5, "firmware-revision": "6.0.0.0165"}
    )


@pytest.mark.parametrize(
    "case", [{"missing": True}, {"model": "MS-VMA1630-0"}, {"driver": 689}, {"stroke": 0}]
)
def test_unknown_point_profile_fails_closed(case):
    with pytest.raises(ValueError):
        draft(source(True, **case), opts(True), "ordered-activities")


def test_export_is_bound_to_input_files(tmp_path):
    files, options = source(True), opts(True)
    for name, number in (("application", 3), ("static", 11), ("dynamic", 12)):
        path = tmp_path / name
        path.write_bytes(files[number])
        setattr(options, name, path)
    report = local_draft(options)
    options.review_sha256 = report["review_sha256"]
    options.output = tmp_path / "local.moi"
    options.application.write_bytes(source(True, stroke=83)[3])
    with pytest.raises(ValueError, match="Review"):
        local_draft(options)
    assert not options.output.exists()
    options.application.write_bytes(files[3])
    assert local_draft(options)["local_copy_written"]


def test_offline_history_is_packed_with_exact_inputs_and_cannot_be_an_unmarked_image(tmp_path):
    import json
    from zipfile import ZipFile

    from bms_tool.moi_identity import seal, sha
    from bms_tool.moi_parameters import ParameterApplication
    from bms_tool.native_parameter_qualification import qualify_parameter_additions

    from .test_native_parallel_inputs import pair, static_row

    files = source(True)
    files[11] += static_row(3668, 8, b"\x82\x00\x08") + static_row(3669, 22, pair(2, 200, 24))
    capture = ParameterApplication(files[3], files[11], files[12], read_box_flow=True)
    effective, merged = capture.compile(inspection_only=True)
    with pytest.raises(ValueError, match="Historical"):
        qualify_parameter_additions(effective, merged)
    with pytest.raises(ValueError, match="historical"):
        capture.compile()
    options = opts(True)
    for name, number in (("application", 3), ("static", 11), ("dynamic", 12)):
        path = tmp_path / name
        path.write_bytes(files[number])
        setattr(options, name, path)
    report = local_draft(options)
    options.review_sha256 = report["review_sha256"]
    options.output = tmp_path / "saved.moi"
    with pytest.raises(ValueError, match="zip"):
        local_draft(options)
    assert not options.output.exists()
    options.output = tmp_path / "review.zip"
    local_draft(options)
    with ZipFile(options.output) as z:
        manifest = json.loads(z.read("review.json"))
        assert manifest.pop("review_sha256") == seal(manifest) == options.review_sha256
        assert manifest["history_restoration_verified"] is False
        assert manifest["historical_box_flow_results"] == capture.box_flow_results
        assert all(files[i] == z.read(f"original/file-{i}.bin") for i in files)
        assert all(sha(z.read(k)) == v for k, v in manifest["bundle_members"].items())
        assert not MoiIdentity(z.read("offline/drawing.moi")).reader.errors


def test_independent_switch_is_required_on_a_fan_request():
    from itertools import product

    from bms_tool.native_inline_primitives import _templates
    from bms_tool.native_parallel_inputs import inspect_inputs
    from bms_tool.native_reheat_60 import Zone60

    from .test_native_parallel_reheat import fan_permit

    files = source(True)
    assert inspect_inputs(files, zone_state=True)["fan_path_matches"]
    compiler = Zone60(files, _templates(MoiIdentity(files[3])), FIRST)
    names, evaluate = fan_permit(compiler)
    for request, proof, airflow, valid in product(
        [0, 1, 2, None], [0, 1, 2, None], [True, False], [True, False]
    ):
        inputs = {
            (13, 8000): request,
            (8, 8000): proof,
            (names["Inline proven average airflow"], 85): airflow,
            (names["Inline complete timed history"], 85): True,
            (names["Inline valid discharge permit"], 85): valid,
            (names["Fan request out of service"], 8000): False,
            (names["Fan status out of service"], 8000): False,
        }
        assert evaluate(inputs) is (
            valid and (request == proof == 1 or (request == proof == 0 and airflow))
        )


@pytest.mark.parametrize("state", [2, 3, 4])
def test_saved_test_status_is_an_enum_only_in_a_complete_offline_history(state):
    import struct

    from bms_tool.mstp import header_crc

    from .test_native_parallel_inputs import pair, static_row

    files = source(True)
    data = struct.pack(">H", state)
    slot = len(files[12])
    files[12] += data + bytes([header_crc(data) ^ 255])
    files[11] += struct.pack(">HIHBBHHH", 16, (612 << 22) | 81, 30033, 0x6F, 9, 612, slot, 0)
    with pytest.raises(ValueError, match="Unqualified"):
        draft(files, opts(True), "ordered-activities")
    files[11] += static_row(3668, 8, b"\x82\x00\x18") + static_row(3669, 22, pair(2, 80, 12))
    if state == 4:
        with pytest.raises(ValueError, match="Unqualified"):
            draft(files, opts(True), "ordered-activities")
    else:
        _, result = draft(files, opts(True), "ordered-activities")
        assert result["output_format"] == "offline-review-zip"


def test_reject_incomplete_test_archive():
    from .test_native_parallel_inputs import static_row

    files = source(True)
    files[11] += static_row(3668, 8, b"\x82\x00\x08")
    with pytest.raises(ValueError, match="complete pair"):
        draft(files, opts(True), "ordered-activities")


@pytest.mark.parametrize("parallel", [True, False])
def test_local_pair_reopens_final_connections_and_rejects_mismatches(parallel):
    from bms_tool.moi_identity import sha
    from bms_tool.native_reheat_60_pair import verify_pair

    files = source(parallel)
    options = opts(parallel)
    control, report = draft(files, options, options.layout)
    options.purpose = "observe"
    observation, original = draft(files, options, options.layout)
    graph = report["compilation"]
    result = report["connection_review"]
    assert result["local_comparison_only"] is True
    assert result["observation_sha256"] == sha(observation)
    assert result["control_sha256"] == sha(control)
    assert "connection_review" not in original
    changed = result["connections"]
    assert len(changed) == (1 if parallel else 2)
    assert all(e["before"][2:] == e["after"][2:] for e in changed)
    assert all(e["before"][:2] != e["after"][:2] for e in changed)
    assert {e["after"][3] for e in changed} == ({7000} if parallel else {7000, 513})
    with pytest.raises(ValueError):
        verify_pair(control, control, graph, parallel=parallel)
    with pytest.raises(ValueError, match="original heat connections"):
        verify_pair(observation, control, {**graph, "control_edges": []}, parallel=parallel)
    with pytest.raises(ValueError, match="inventory"):
        verify_pair(observation, control, graph, parallel=not parallel)
    wrong, _ = draft(source(parallel, stroke=86), options, options.layout)
    with pytest.raises(ValueError, match="outside"):
        verify_pair(wrong, control, graph, parallel=parallel)


@pytest.mark.parametrize("parallel", [True, False])
def test_observation_signal_plan_is_bound_to_the_non_actuating_image(parallel):
    from bms_tool.moi_identity import sha
    from bms_tool.native_reheat_60 import observation_plan

    files, options = source(parallel), opts(parallel)
    connected, proposal = draft(files, options, options.layout)
    options.purpose = "observe"
    observed, review = draft(files, options, options.layout)
    plan = review["observation_readback"]
    assert plan == proposal["observation_readback"]
    assert plan["sampled"] is False
    assert plan["observation_sha256"] == sha(observed) != sha(connected)
    assert len(set(plan["signals"]["registers"])) == 30
    graph = review["compilation"]
    controls = plan["signals"]["control"]
    assert controls["actual_valve"] == [graph["points"]["valve"], 85]
    assert controls["limit"] == [graph["new_avs"]["MAX-DA-T"]["object"], 85]
    assert ("fan_contact" in controls) is parallel
    if parallel:
        assert controls["fan_contact"] == [graph["points"]["fan_status"], 85]
        assert controls["fan_command"] == [graph["points"]["fan_command"], 85]
    assert plan["expected_timers"]["history"] == {
        "object": graph["runtime"]["ready"],
        "seconds": 30,
    }
    with pytest.raises(ValueError, match="observation drawing"):
        observation_plan(connected, graph)
    with pytest.raises(ValueError, match="observation drawing"):
        observation_plan(connected, proposal["compilation"])
    with pytest.raises(ValueError, match="ambiguous grouped signal"):
        observation_plan(observed, {**graph, "runtime": {**graph["runtime"], "timer": "558,1"}})
