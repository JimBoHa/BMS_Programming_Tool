"""Local follower drawings retain the original master and physical proof input."""

import json
import sys
from itertools import product

import pytest
from bacpypes3.primitivedata import (
    Boolean,
    CharacterString,
    Enumerated,
    ObjectIdentifier,
    Real,
    Unsigned,
)
from bms_tool.__main__ import main
from bms_tool.moi_application import _structs
from bms_tool.moi_identity import MoiIdentity
from bms_tool.native_inline_monitor import atoms, record
from bms_tool.native_inline_primitives import catalogue
from bms_tool.native_inputs import archive, encoded, raw_property, replace_properties
from bms_tool.native_parallel_reheat import topology
from bms_tool.native_parallel_sequence import FollowerSequence, compare_pair, compile_parallel

from .test_native_parallel_reheat import FIRST, fan_permit, sample

MASTER = 3098765


def follower(fault=None):
    files = sample()
    app = MoiIdentity(files[3])
    read = app.reader.scalar
    (root,) = (r for r in app.records if r["class_id"] == 575)
    ref = read(root, 32527)
    rows = []
    blocks = []
    for index, (name, typ, fn, source) in enumerate(
        (
            ("MSTRFAN-C", 19, 1362, 4),
            ("MSTRHTG-O", 2, 1363, 1),
            ("MSTRFLOW-S", 19, 6668, 19),
            ("MSTRFLOW-PERCENT", 2, 1371, 2),
        )
    ):
        num = 950 + index
        blocks.append((typ, num))
        addr = MASTER + int(fault == name)
        if index == 0 and fault == "source":
            source = 3
        link = (
            encoded(ObjectIdentifier((source, 300 + index)))
            + encoded(Enumerated(81 if fault == "attribute" else 85))
            + encoded(Unsigned(1 if fault == "array" else 65535))
            + encoded(ObjectIdentifier((8, addr)))
        )
        fields = {
            748: link,
            2390: encoded(CharacterString(name)),
            2567: encoded(Boolean(True)),
            3365: encoded(Enumerated(7000 if fault == "port" else 7000 + index)),
            3670: encoded(Enumerated(fn)),
            3807: encoded(Boolean(fault != "hidden")),
        }
        if typ == 19:
            fields.update(
                {
                    74: encoded(Unsigned(2 if index == 0 else 8)),
                    931: encoded(Enumerated(647 if index == 0 else 1616)),
                    3113: encoded(Enumerated(1 if fault == "start" else 0)),
                }
            )
            if index == 0:
                names = ["On", "Off"] if fault == "reversed" else ["Off", "On"]
                fields[110] = atoms(CharacterString, names)
        else:
            fields[117] = encoded(Enumerated(84 if fault == "units" else 98))
            fields[3113] = encoded(Real(30 if fault == "warm" else 0))
        if index == 3 and fault == "unbound":
            del fields[748]
        rows.append(record(528 if typ == 19 else 526, num, typ, f"{ref}.{typ}_{num}", fields))

    edges = [
        tuple(map(int, e)) for e in _structs(root["properties"][3118]["tags"], (Unsigned,) * 4)
    ]
    edges.remove((6, 800, 7, 7000))
    edges.remove((10, 85, 11, 7000))
    edges += [(12, 663, 11, 7000), (13, 663, 7, 7000)]
    if fault == "bypass":
        edges[-1] = (6, 800, 7, 7000)
    if fault == "competing":
        edges.append((10, 85, 12, 513))
    if fault == "fan":
        edges[-2] = (10, 85, 11, 7000)
    order = [8, 0, 1, 2, 3, 12, 13, 14, 15, 4, 5, 9, 10, 6, 7, 11]
    if fault == "late":
        order.remove(13)
        order.append(13)
    header = {
        3375: raw_property(app, root, 3375)[:-1] + atoms(ObjectIdentifier, blocks),
        3117: atoms(Unsigned, order),
        3118: b"".join(b"\x3e" + atoms(Unsigned, e) + b"\x3f" for e in edges),
    }
    body = []
    for r in app.records:
        if r is root:
            body.append(replace_properties(app, r, header))
        elif read(r, 2390) == "ZNT-SP":
            body.append(
                replace_properties(
                    app,
                    r,
                    {
                        2390: encoded(CharacterString("HTG-MAXFLOW")),
                        117: encoded(Enumerated(84)),
                        3670: encoded(Enumerated(110)),
                    },
                )
            )
        elif read(r, 2390) == "HTG-EN":
            body.append(replace_properties(app, r, {2390: encoded(CharacterString("Mode"))}))
        else:
            body.append(app.data[r["offset"] : r["end_offset"]])
    return {**files, 3: archive(app, body + rows)}


@pytest.mark.parametrize(
    "fault",
    [
        "MSTRFAN-C",
        "MSTRHTG-O",
        "MSTRFLOW-S",
        "MSTRFLOW-PERCENT",
        "source",
        "attribute",
        "array",
        "port",
        "hidden",
        "start",
        "reversed",
        "units",
        "warm",
        "unbound",
        "bypass",
        "competing",
        "fan",
        "late",
    ],
)
def test_missing_or_inconsistent_sources_do_not_qualify(fault):
    app = MoiIdentity(follower(fault)[3])
    assert not app.reader.errors
    (root,) = (r for r in app.records if r["class_id"] == 575)
    graph = app.reader.diagram(app.reader.scalar(root, 32527), retained_activity_refs=True)
    with pytest.raises(ValueError):
        topology(app, graph, master_instance=MASTER)


@pytest.mark.parametrize("low_gain", [False, True])
def test_follower_pair_preserves_master_sources(low_gain):
    files = follower()
    options = dict(master_instance=MASTER, low_gain=low_gain)
    obs, info = compile_parallel(files, FIRST, purpose="observe", **options)
    ctl, report = compile_parallel(files, FIRST, purpose="control", **options)
    delta = compare_pair(files, obs, ctl, **options)
    assert delta["destination"] == "HTG-O" and delta["changed_connections"] == 1
    assert delta["fan_wiring_unchanged"]
    before = MoiIdentity(files[3])
    for meta, image in [(info, obs), (report, ctl)]:
        assert meta["profile"] == "native-follower-reheat-draft/1"
        assert len(meta["master_bindings"]) == 4
        assert not meta["production_transfer_qualified"] and not meta["controller_queries"]
        assert not meta["master_identity_verified"] and not meta["communication_freshness_verified"]
        assert meta["compilation"]["activity_layout"]["flattened_schedule_verified"]
        active = MoiIdentity(image)
        assert not active.reader.errors
        for ref, row in before.reader.records.items():
            if 748 in row["properties"] or before.reader.scalar(row, 2390) == "HTG-MAXFLOW":
                assert row["sha256"] == active.reader.records[ref]["sha256"]
    with pytest.raises(ValueError):
        compare_pair(files, obs, ctl, master_instance=MASTER + 1, low_gain=low_gain)


def test_master_demand_cannot_bypass_local_proof_or_temperature():
    files = follower()
    compiler = FollowerSequence(files, catalogue(files[3]), FIRST, MASTER)
    names, evaluate = fan_permit(compiler, "Inline automatic heat permitted")
    for request, proof, primary, safe, demand in product(
        [0, 1], [0, 1], [True, False], [True, False], [None, -1, 0, 0.1, 100, 101]
    ):
        inputs = {
            (12, 663): request,
            (13, 663): demand,
            (8, 8000): proof,
            (names["Inline proven average airflow"], 85): primary,
            (names["Inline complete timed history"], 85): True,
            (names["Inline valid discharge permit"], 85): safe,
            (names["Fan request out of service"], 8000): False,
            (names["Fan status out of service"], 8000): False,
        }
        expected = (
            safe
            and demand is not None
            and 0 < demand <= 100
            and (request == proof == 1 or (request == proof == 0 and primary))
        )
        assert evaluate(inputs) is expected


def test_follower_selection_and_review_require_a_distinct_expected_master(
    monkeypatch, tmp_path, capsys
):
    files = follower()
    for wrong in (None, True, 4194303, -1, MoiIdentity(files[3]).instance):
        with pytest.raises(ValueError):
            compile_parallel(files, FIRST, purpose="observe", master_instance=wrong)
    args = ["bms-tool", "parallel-reheat-draft", "--first-instance", str(FIRST)]
    for name, n in (("application", 3), ("static", 11), ("dynamic", 12)):
        p = tmp_path / name
        p.write_bytes(files[n])
        args += ["--" + name, str(p)]
    monkeypatch.setattr(sys, "argv", [*args, "--master-instance", str(MASTER)])
    main()
    review = json.loads(capsys.readouterr().out)
    assert review["purpose"] == "observe" and not review["local_copy_written"]
    assert {r["source_device"] for r in review["master_bindings"].values()} == {f"device,{MASTER}"}
    destination = tmp_path / "unapproved.moi"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            *args,
            "--master-instance",
            str(MASTER + 1),
            "--review-sha256",
            review["review_sha256"],
            "--output",
            str(destination),
        ],
    )
    with pytest.raises(ValueError):
        main()
    assert not destination.exists()
