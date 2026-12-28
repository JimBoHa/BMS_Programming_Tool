"""Parallel fan requests produced by an existing local zone-state activity."""

import json
import sys
from itertools import product

import pytest
from bacpypes3.primitivedata import CharacterString, Enumerated, ObjectIdentifier, Unsigned
from bms_tool.__main__ import main
from bms_tool.moi_application import _structs
from bms_tool.moi_identity import MoiIdentity
from bms_tool.native_inline_monitor import atoms, record
from bms_tool.native_inline_primitives import catalogue
from bms_tool.native_inputs import archive, encoded, raw_property, replace_properties
from bms_tool.native_parallel_reheat import topology
from bms_tool.native_parallel_sequence import ZoneStateSequence, compare_pair, compile_parallel

from .test_native_parallel_reheat import FIRST, fan_permit, sample


def zone_source(*, model="MS-VMA1630-0", sensor=614, relay_first=False, fault=None):
    files = sample(model, miswire=fault == "sensor")
    app = MoiIdentity(files[3])
    read = app.reader.scalar
    (root,) = (r for r in app.records if r["class_id"] == 575)
    ref = read(root, 32527)
    zone, fan = f"{ref}.536_850", f"{ref}.536_851"
    hierarchy = f"{fan}.543_852"
    edges = [
        tuple(map(int, v)) for v in _structs(root["properties"][3118]["tags"], (Unsigned,) * 4)
    ]
    edges.remove((10, 85, 11, 7000))
    edges.extend([(12, 8000, 9, 7012), (12, 8000, 13, 7000), (13, 8000, 11, 7000)])
    if fault == "bypass":
        edges[-1] = (10, 85, 11, 7000)
    if fault == "contact":
        edges.append((10, 85, 8, 513))
    if fault == "second source":
        edges.append((10, 85, 13, 7001))
    if fault == "other selector":
        edges[-3] = (10, 85, 9, 7012)
    order = [8, 0, 1, 2, 3, 4, 5, 12, 13, 9, 10, 6, 7, 11]
    if relay_first:
        order[-2:] = [11, 7]
    if fault == "late":
        order.remove(13)
        order.append(13)

    def wires(rows):
        return b"".join(b"\x3e" + atoms(Unsigned, e) + b"\x3f" for e in rows)

    fields = {
        3375: raw_property(app, root, 3375)[:-1]
        + atoms(ObjectIdentifier, [(536, 850), (536, 851)]),
        3117: atoms(Unsigned, order),
        3118: wires(edges),
    }
    rows = []
    for row in app.records:
        if row is root:
            rows.append(replace_properties(app, row, fields))
        elif row["class_id"] == 556 and read(row, 2390) == "SF-S":
            rows.append(replace_properties(app, row, {3670: encoded(Enumerated(sensor))}))
        else:
            rows.append(app.data[row["offset"] : row["end_offset"]])

    def add(cid, num, typ, host, props):
        path = f"{host}.{typ}_{num}"
        attrs = {k: v if isinstance(v, bytes) else encoded(v) for k, v in props.items()}
        rows.append(record(cid, num, typ, path, attrs))

    zone_fields = {74: Unsigned(7), 931: Enumerated(408)}
    add(536, 850, 536, ref, {3670: Enumerated(6687)})
    add(529, 853, 19, zone, {**zone_fields, 3365: Enumerated(8000), 3670: Enumerated(37)})
    add(528, 854, 19, f"{ref}.540_814", {**zone_fields, 3365: Enumerated(7012)})
    add(
        536,
        851,
        536,
        ref,
        {
            3670: Enumerated(1),
            2390: CharacterString("FAN OUTPUT"),
            3375: atoms(ObjectIdentifier, [(19, 855), (543, 852), (19, 856)]),
            3117: atoms(Unsigned, (1, 0, 2) if fault == "order" else (0, 1, 2)),
            3118: wires([(0, 663, 1, 7000), (1, 32520, 2, 513 if fault != "internal" else 512)]),
        },
    )
    add(
        528,
        855,
        19,
        fan,
        {**zone_fields, 3365: Enumerated(7000), 3670: Enumerated(231)},
    )
    add(
        529,
        856,
        19,
        fan,
        {
            74: Unsigned(3 if fault == "range" else 2),
            2390: CharacterString("FAN-C"),
            3365: Enumerated(8000),
            3670: Enumerated(234),
        },
    )

    def decision(state, value):
        return (
            b"\x3e\x4e\x5e"
            + atoms(Unsigned, [0, state])
            + b"\x5f\x5e"
            + atoms(Unsigned, [0, 65535])
            + b"\x5f\x4f"
            + encoded(Unsigned(value))
            + b"\x3f"
        )

    cases = decision(7 if fault == "state" else 1, 2 if fault == "decision" else 1)
    cases += decision(65535, 0)
    if fault == "framing":
        cases += encoded(Unsigned(0))
    add(543, 852, 543, fan, {3670: Enumerated(10), 3138: cases})
    add(528, 857, 19, hierarchy, {**zone_fields, 3365: Enumerated(7000)})
    add(530, 858, 5, hierarchy, {3365: Enumerated(7001)})
    add(529, 859, 19, hierarchy, {74: Unsigned(2), 3365: Enumerated(32520)})
    return {**files, 3: archive(app, rows)}


@pytest.mark.parametrize(
    "fault",
    [
        "sensor",
        "bypass",
        "contact",
        "second source",
        "other selector",
        "late",
        "internal",
        "order",
        "range",
        "state",
        "decision",
        "framing",
    ],
)
def test_unverified_fan_decisions_are_rejected(fault):
    app = MoiIdentity(zone_source(fault=fault)[3])
    assert not app.reader.errors
    (root,) = (r for r in app.records if r["class_id"] == 575)
    graph = app.reader.diagram(app.reader.scalar(root, 32527), retained_activity_refs=True)
    with pytest.raises(ValueError):
        topology(app, graph, zone_state=True)


@pytest.mark.parametrize("sensor,relay_first", [(614, True), (790, False)])
def test_preserve_zone_policy_and_rewire_only_the_valve(sensor, relay_first):
    files = zone_source(sensor=sensor, relay_first=relay_first)
    obs, report = compile_parallel(files, FIRST, purpose="observe", zone_state=True)
    ctl, review = compile_parallel(files, FIRST, purpose="control", zone_state=True)
    delta = compare_pair(files, obs, ctl, zone_state=True)
    assert delta["changed_connections"] == 1 and delta["destination"] == "HTG-O"
    assert delta["fan_wiring_unchanged"]
    for r in (report, review):
        assert r["profile"] == "native-zone-state-reheat-draft/1"
        assert r["fan_signals"] == {"fan_request": [13, 8000], "fan_proof": [8, 8000]}
        assert not r["controller_queries"] and not r["production_transfer_qualified"]
        assert not r["physical_proof_verified"]
        assert r["compilation"]["activity_layout"]["flattened_schedule_verified"]
    before = MoiIdentity(files[3])
    for data in (obs, ctl):
        current = MoiIdentity(data)
        for ref, row in before.reader.records.items():
            if ".536_851" in ref or ".536_850" in ref or ref == "controller/relay":
                assert row["sha256"] == current.reader.records[ref]["sha256"]
    with pytest.raises(ValueError):
        compare_pair(files, obs, ctl)


def test_zone_permit_uses_the_last_command_decision_and_physical_proof():
    files = zone_source()
    compiler = ZoneStateSequence(files, catalogue(files[3]), FIRST)
    names, evaluate = fan_permit(compiler)
    for request, proof, primary in product([0, 1, 2, None], [0, 1, 2, None], [True, False]):
        signals = {
            (13, 8000): request,
            (8, 8000): proof,
            (names["Inline proven average airflow"], 85): primary,
            (names["Inline complete timed history"], 85): True,
            (names["Inline valid discharge permit"], 85): True,
            (names["Fan request out of service"], 8000): False,
            (names["Fan status out of service"], 8000): False,
        }
        assert evaluate(signals) is (request == proof == 1 or (request == proof == 0 and primary))


def test_local_cli_keeps_relay_speed_and_zone_profiles_separate(monkeypatch, capsys, tmp_path):
    files = zone_source()
    args = ["bms-tool", "parallel-reheat-draft", "--zone-state", "--first-instance", str(FIRST)]
    for name, num in (("application", 3), ("static", 11), ("dynamic", 12)):
        path = tmp_path / name
        path.write_bytes(files[num])
        args += ["--" + name, str(path)]
    monkeypatch.setattr(sys, "argv", args)
    main()
    result = json.loads(capsys.readouterr().out)
    assert result["profile"] == "native-zone-state-reheat-draft/1"
    assert result["purpose"] == "observe" and not result["local_copy_written"]
    monkeypatch.setattr(sys, "argv", [*args, "--variable-speed"])
    with pytest.raises(SystemExit) as stop:
        main()
    assert stop.value.code == 2
    with pytest.raises(ValueError, match="one fan profile"):
        compile_parallel(files, FIRST, purpose="observe", zone_state=True, variable_speed=True)
    with pytest.raises(ValueError):
        compile_parallel(sample(), FIRST, purpose="observe", zone_state=True)
