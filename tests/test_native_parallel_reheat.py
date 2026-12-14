"""Synthetic release-62 graph with separate binary fan command and current switch."""

import pytest
from bacpypes3.primitivedata import (
    Boolean,
    CharacterString,
    Enumerated,
    ObjectIdentifier,
    Real,
    Unsigned,
)
from bms_tool import native_parallel_reheat as parallel
from bms_tool.moi_identity import MoiIdentity
from bms_tool.native_inline_draft import compile_draft
from bms_tool.native_inline_monitor import atoms, record
from bms_tool.native_inputs import archive, encoded, raw_property, replace_properties

from .test_native_inline_activity_drawing import drawing_source

FIRST = 24000


def local_reference(ref, prop=85):
    return (
        b"\x3e" + encoded(CharacterString(ref)) + b"\x4e\x4f" + encoded(Enumerated(prop)) + b"\x3f"
    )


def sample(
    model="MS-VMA1630-0",
    *,
    contact=2,
    relay=1,
    link=85,
    states=2,
    selector=8001,
    miswire=False,
    bad_order=False,
    wrong_polarity=False,
    shifted=False,
    source=drawing_source,
):
    files = source(model)
    app = MoiIdentity(files[3])
    read = app.reader.scalar
    (root,) = (r for r in app.records if r["class_id"] == 575)
    ref = read(root, 32527)
    extra = []

    def add(cid, num, typ, path, fields):
        props = {k: v if isinstance(v, bytes) else encoded(v) for k, v in fields.items()}
        extra.append(record(cid, num, typ, path, props))

    bi, bo = 812, 813
    proof, command = "controller/current", "controller/relay"
    binary = {4: CharacterString("On"), 46: CharacterString("Off"), 931: Enumerated(83)}
    add(
        242,
        bi,
        3,
        proof,
        {
            **binary,
            2390: CharacterString("SF-S"),
            31: CharacterString(f"UI IN{contact}"),
            519: Unsigned(contact),
        },
    )
    add(
        239,
        bo,
        4,
        command,
        {
            **binary,
            2390: CharacterString("SF-C"),
            31: CharacterString(f"BO OUT{relay}"),
            990: Unsigned(relay),
            518: Enumerated(int(wrong_polarity)),
        },
    )
    blocks = [(556, bi), (540, 814), (592, 815), (555, bo)]
    sense, request, gate, output = [f"{ref}.{cid}_{num}" for cid, num in blocks]
    add(
        556,
        bi,
        556,
        sense,
        {
            2390: CharacterString("SF-S"),
            3670: Enumerated(790),
            3399: local_reference(command if miswire else proof, link),
            3184: atoms(Enumerated, (8000, 86)),
        },
    )
    add(540, 814, 540, request, {3670: Enumerated(83)})
    add(592, 815, 592, gate, {3670: Enumerated(656)})
    add(
        555,
        bo,
        555,
        output,
        {
            2390: CharacterString("SF-C"),
            3670: Enumerated(693),
            3672: local_reference(proof if shifted else command),
        },
    )
    for n, (parent, cid, pin) in enumerate(
        [
            (sense, 529, 8000),
            (request, 529, 8001),
            (gate, 528, 513),
            (gate, 529, 85),
            (output, 528, 7000),
        ],
        900,
    ):
        add(
            cid,
            n,
            19,
            f"{parent}.19_{n}",
            {
                3365: Enumerated(pin),
                74: Unsigned(states),
                931: Enumerated(647),
                3113: Enumerated(0),
            },
        )
    add(526, 940, 2, f"{output}.2_940", {3365: Enumerated(86), 3113: Real(16)})
    add(530, 941, 5, f"{request}.5_941", {3365: Enumerated(7008), 3113: Boolean(False)})
    add(531, 942, 5, f"{ref}.592_23.5_942", {3365: Enumerated(85), 3113: Boolean(False)})
    wires = [(5, 85, 9, 7008), (9, selector, 10, 513), (10, 85, 11, 7000)]
    order = [8, 0, 1, 2, 3, 4, 5, 9, 10, 6, 7, 11]
    if bad_order:
        order.remove(10)
        order.append(10)
    fields = {
        3375: raw_property(app, root, 3375)[:-1] + atoms(ObjectIdentifier, blocks),
        3117: atoms(Unsigned, order),
        3118: raw_property(app, root, 3118)[:-1]
        + b"".join(b"\x3e" + atoms(Unsigned, edge) + b"\x3f" for edge in wires),
    }
    rows = []
    for row in app.records:
        if row is root:
            rows.append(replace_properties(app, row, fields))
        elif row["class_id"] == 555:
            rows.append(
                replace_properties(
                    app,
                    row,
                    {3672: local_reference("controller/valve"), 3670: encoded(Enumerated(689))},
                )
            )
        elif row["class_id"] == 240 and read(row, 2390) == "DA-T":
            rows.append(replace_properties(app, row, {519: encoded(Unsigned(1))}))
        else:
            rows.append(app.data[row["offset"] : row["end_offset"]])
    return {**files, 3: archive(app, rows + extra)}


def test_parallel_fan_is_a_separate_profile():
    files = sample()
    with pytest.raises(ValueError, match="inline"):
        compile_draft(files, None, FIRST, "control", "ordered-activities", "alternating-pulses")
    proof = parallel.inspect(files)
    assert proof["points"]["fan_command"] == "binary-output,813"
    assert proof["points"]["fan_status"] == "binary-input,812"
    assert proof["physical_proof_verified"] is False
    assert proof["writes"] == 0


@pytest.mark.parametrize(
    "case",
    [
        dict(contact=1),
        dict(relay=3),
        dict(link=81),
        dict(states=3),
        dict(selector=8004),
        dict(miswire=True),
        dict(bad_order=True),
        dict(wrong_polarity=True),
        dict(shifted=True),
    ],
)
def test_unverified_assignment_cannot_qualify(case):
    with pytest.raises(ValueError):
        parallel.inspect(sample(**case))


@pytest.mark.parametrize("model", ["MS-VMA1630-0", "FX-PCV1630-0"])
def test_pair_changes_one_connection_and_preserves_every_other_property(model):
    from bms_tool.native_parallel_sequence import compare_pair, compile_parallel
    from bms_tool.native_snapshot_restore import records

    files = sample(model)
    obs, review = compile_parallel(files, FIRST, purpose="observe")
    ctl, active = compile_parallel(files, FIRST, purpose="control")
    delta = compare_pair(files, obs, ctl)
    assert delta["destination"] == "HTG-O"
    assert delta["fan_wiring_unchanged"] is True and delta["changed_connections"] == 1
    assert list(records(MoiIdentity(obs))) == list(records(MoiIdentity(ctl)))
    for r, expected in ((review, 0), (active, 1)):
        g = r["compilation"]
        assert not r["controller_queries"] and not r["production_transfer_qualified"]
        assert not g["field_execution_verified"] and g["old_wires_replaced"] == expected
        assert g["activity_layout"]["flattened_schedule_verified"]
        assert len(g["fan_converters"]) == 6
        assert {k: v["default"] for k, v in g["new_avs"].items()} == {
            "MAX-DA-T": 125.0,
            "VLV-LOCKOUT-CFM": 30.0,
        }
    with pytest.raises(ValueError):
        compare_pair(files, obs, obs)
    with pytest.raises(ValueError):
        compare_pair(files, ctl, obs)


def test_local_parallel_review_is_sealed_and_never_overwrites_files(tmp_path, monkeypatch, capsys):
    import json
    import sys

    from bms_tool.__main__ import main

    files = sample()
    argv = ["bms-tool", "parallel-reheat-draft", "--first-instance", str(FIRST)]
    for key, n in (("application", 3), ("static", 11), ("dynamic", 12)):
        path = tmp_path / f"input-{n}"
        path.write_bytes(files[n])
        argv.extend(["--" + key, str(path)])
    monkeypatch.setattr(sys, "argv", argv)
    main()
    r = json.loads(capsys.readouterr().out)
    assert r["purpose"] == "observe" and not r["local_copy_written"]
    out = tmp_path / "saved.moi"
    argv.extend(["--output", str(out), "--review-sha256", r["review_sha256"]])
    monkeypatch.setattr(sys, "argv", [*argv, "--purpose", "control"])
    with pytest.raises(ValueError, match="Review"):
        main()
    assert not out.exists()
    monkeypatch.setattr(sys, "argv", argv)
    main()
    assert json.loads(capsys.readouterr().out)["local_copy_written"]
    assert not MoiIdentity(out.read_bytes()).reader.errors
    with pytest.raises(FileExistsError):
        main()
    fresh = [*argv[:-4], "--purpose", "control"]
    monkeypatch.setattr(sys, "argv", fresh)
    main()
    control = json.loads(capsys.readouterr().out)
    assert control["valve_connection"]["changed_connections"] == 1
    assert control["valve_connection"]["fan_wiring_unchanged"]
    assert not control["production_transfer_qualified"]
    from bms_tool import native_parallel_sequence as sequence

    def reject(*args):
        raise ValueError("Unexpected connection")

    target = tmp_path / "unqualified.moi"
    monkeypatch.setattr(sequence, "compare_pair", reject)
    monkeypatch.setattr(
        sys, "argv", [*fresh, "--output", str(target), "--review-sha256", control["review_sha256"]]
    )
    with pytest.raises(ValueError, match="Unexpected connection"):
        main()
    assert not target.exists()


def fan_permit(compiler, target="Inline temperature and airflow proven"):
    """Evaluate the compiled native gates, including their actual pins and defaults."""
    compiler.body()
    image, _ = compiler.export(shadow=True)
    app = MoiIdentity(image)
    root = app.reader.diagram(compiler.rootref, retained_activity_refs=True)
    blocks = root["blocks"]
    refs = {b["ref"]: i for i, b in enumerate(blocks)}
    by_name = {b["name"]: i for i, b in enumerate(blocks)}
    values = {}
    incoming = {
        (refs[e["target_ref"]], e["target_port"]): (refs[e["source_ref"]], e["source_port"])
        for e in root["connections"]
    }
    read = app.reader.scalar
    defaults = {
        (refs[parent], read(rec, 3365)): read(rec, 3113)
        for ref, rec in app.reader.records.items()
        if (parent := ref.rpartition(".")[0]) in refs and read(rec, 3365) is not None
    }

    def result(node, pin):
        if (node, pin) in values:
            return values[node, pin]
        ref = blocks[node]["ref"]
        rec = app.reader.records[ref]
        fn = read(rec, 3670)
        assert pin == 85, (ref, pin)

        def get(key):
            port = node, key
            return result(*incoming[port]) if port in incoming else defaults[port]

        if fn == 34:
            assert read(rec, 518) == 5
            return get(50083) == get(50084)
        if fn in (21, 22, 23):
            return get(513) is not None
        if fn in (24, 25):
            pins = sorted(k for i, k in defaults if i == node and k >= 7000)
            return (all if fn == 24 else any)(get(k) for k in pins)
        if fn == 14:
            return get(7001 if get(961) else 7000)
        if fn in (28, 32):
            left, right = get(50083), get(50084)
            assert read(rec, 518) == (1 if fn == 28 else 3)
            return left > right if fn == 28 else left >= right
        raise AssertionError((fn, blocks[node]["name"]))

    permit = by_name[target]

    def evaluate(inputs):
        nonlocal values
        values = inputs
        return result(permit, 85)

    return by_name, evaluate


def test_native_fan_permit_for_recirc_primary_mismatch_and_bad_signals():
    from itertools import product

    from bms_tool.native_inline_primitives import catalogue
    from bms_tool.native_parallel_sequence import ParallelSequence

    files = sample()
    compiler = ParallelSequence(files, catalogue(files[3]), FIRST)
    by_name, evaluate = fan_permit(compiler)
    for cmd, status, flow, ready, thermal, coos, soos in product(
        [0, 1, 2, None],
        [0, 1, 2, None],
        [False, True],
        [False, True],
        [False, True],
        [False, True, None],
        [False, True, None],
    ):
        values = {
            compiler.fan_signals["fan_request"]: cmd,
            compiler.fan_signals["fan_proof"]: status,
            (by_name["Inline proven average airflow"], 85): flow,
            (by_name["Inline complete timed history"], 85): ready,
            (by_name["Inline valid discharge permit"], 85): thermal,
            (by_name["Fan request out of service"], 8000): coos,
            (by_name["Fan status out of service"], 8000): soos,
        }
        expect = (
            thermal
            and ready
            and coos is False
            and soos is False
            and (cmd == status == 1 or (cmd == status == 0 and flow))
        )
        assert evaluate(values) is expect
