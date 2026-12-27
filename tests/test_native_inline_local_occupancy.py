"""A Not Set input must lead to the exact, independently observed Unoccupied fallback."""

from types import SimpleNamespace

import pytest
from bacpypes3.primitivedata import CharacterString, Enumerated, ObjectIdentifier, Unsigned
from bms_tool.moi_identity import MoiIdentity
from bms_tool.native_inline_local_occupancy import binding, confirm
from bms_tool.native_inline_monitor_transfer import guard_network_commands
from bms_tool.native_inputs import archive, encoded, native_record, replace_properties

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_handoff import MODE, SCHEDULE, array, original, read_only
from .test_native_inline_monitor import ROOT

MOD = "524,47"
REF = ROOT + ".524_47"
OUT = "multi-state-value,48"


def drawing(default=1, port=663, *, source=None):
    files = original(source)
    app = MoiIdentity(files[3])

    def values(cls, items):
        return b"".join(encoded(cls(x)) for x in items)

    root = app.reader.records[ROOT]
    update = {
        3375: values(ObjectIdentifier, [(556, 10), (570, 12), (536, 18), (19, 40), (524, 47)]),
        3117: values(Unsigned, [2, 0, 1, 3, 4]),
        3118: b"".join(
            b"\x3e" + values(Unsigned, x) + b"\x3f"
            for x in [[0, 8000, 1, 3504], [3, port, 4, 50208]]
        ),
    }
    rows = [
        replace_properties(app, r, update)
        if r["offset"] == root["offset"]
        else app.data[r["offset"] : r["end_offset"]]
        for r in app.records
    ]
    rows.append(
        native_record(
            524,
            47,
            [
                (75, encoded(ObjectIdentifier(MOD))),
                (32527, encoded(CharacterString(REF))),
                (3111, encoded(Enumerated(default))),
            ],
        )
    )
    rows.append(
        native_record(
            529,
            48,
            [
                (75, encoded(ObjectIdentifier(OUT))),
                (32527, encoded(CharacterString(REF + ".19_48"))),
                (2390, encoded(CharacterString("EFF-OCC"))),
            ],
        )
    )
    return {**files, 3: archive(app, rows)}


def peer():
    points, native, identity = read_only()
    identity["firmware-revision"] = "6.2.0.1054"
    points[MODE]["priority-array"] = array(None)
    points[SCHEDULE].update(
        {"relinquish-default": 4, "state-text": ["Occupied", "UnOccupied", "Standby", "Not Set"]}
    )
    points[OUT] = {**points[SCHEDULE], "object-name": "EFF-OCC"}
    attrs = {75: MOD, 77: REF, 3111: 1, 3110: 0, 3112: 4, 50209: 2, 50208: 1, 50032: 1, 3132: False}

    async def prop(session, obj, pid, kind):
        assert obj == MOD
        return kind(attrs[pid])

    native.input_atomic = prop
    options = SimpleNamespace(
        window_probe="clock-30", scheduled_reissue_object=SCHEDULE, local_unoccupied_module=MOD
    )
    return points, attrs, native, identity, options


def test_explicit_wiring_and_saved_default():
    assert binding(drawing(), ROOT, SCHEDULE, MOD)["effective_output"] == OUT
    for files in (drawing(default=0), drawing(port=85), original()):
        with pytest.raises(ValueError):
            binding(files, ROOT, SCHEDULE, MOD)


async def test_surviving_command_and_absent_command_are_distinct():
    points, attrs, native, identity, options = peer()
    files = drawing()
    result = await guard_network_commands(native, None, identity, files, ROOT, options)
    assert result["local_default"] == "Unoccupied" and result["status"] == "present"
    selected = binding(files, ROOT, SCHEDULE, MOD)
    points[SCHEDULE].update({"present-value": 4, "priority-array": array(None)})
    attrs[50208] = 3
    report = await confirm(native, None, selected, array(None), after_restart=True)
    assert report["status"] == "cleared" and report["effective"] == "Unoccupied"
    with pytest.raises(ValueError):
        await guard_network_commands(native, None, identity, files, ROOT, options)


@pytest.mark.parametrize(
    "pid,value",
    [
        (3111, 0),
        (3110, 1),
        (3112, 0),
        (50209, 0),
        (50208, 3),
        (50032, 0),
        (3132, True),
        (75, "524,12"),
        (77, "another module"),
    ],
)
async def test_override_bypass_wiring_or_live_default_mismatch(pid, value):
    points, attrs, native, identity, options = peer()
    attrs[pid] = value
    with pytest.raises(ValueError):
        await guard_network_commands(native, None, identity, drawing(), ROOT, options)


async def test_cannot_infer_local_default_from_label():
    points, attrs, native, identity, options = peer()
    files = drawing()
    options.local_unoccupied_module = None
    with pytest.raises(ValueError):
        await guard_network_commands(native, None, identity, files, ROOT, options)
    options.local_unoccupied_module = MOD
    points[OUT]["present-value"] = 1
    with pytest.raises(ValueError):
        await guard_network_commands(native, None, identity, files, ROOT, options)


@pytest.mark.parametrize("changed", [False, True])
async def test_local_fallback_routed_diagnostic(native_link, monkeypatch, changed):
    from types import MethodType

    from bacpypes3.apdu import ReadPropertyACK
    from bacpypes3.constructeddata import Any, ArrayOf
    from bacpypes3.primitivedata import Boolean
    from bms_tool.native_inline_monitor import compile_monitor
    from bms_tool.native_inline_monitor_transfer import ClockMonitorReview, MonitorApply, review

    from .test_native_inline_monitor import observation_peer
    from .test_native_inline_register import station
    from .test_native_window_observation import collect_before_restore, install_budget_peer

    node, _, _, service, target = native_link
    collect_before_restore(service, monkeypatch)
    observation_peer(node, "", first_instance=2020, allocated_count=642)
    install_budget_peer(node)
    node.files = drawing(source=station())
    expected, _ = compile_monitor(node.files, 2020, window_probe="clock-30")
    # Parse the expected image before the peer and client share the timed
    # exchange. The peer keys on every byte it receives at end-restore.
    node.decode_image(expected)
    decoded_before = node.decode_image.cache_info()
    data, attrs, _, _, _ = peer()
    delegate = node.do_ReadPropertyRequest

    async def read(self, request):
        obj = str(request.objectIdentifier)
        if obj not in (OUT, SCHEDULE, MODE, MOD):
            return await delegate(request)
        pid = int(request.propertyIdentifier)
        cleared = ("state", "end-restore") in self.events
        if obj == MOD:
            cls = {75: ObjectIdentifier, 77: CharacterString, 3132: Boolean}.get(pid, Enumerated)
            value = cls(3 if cleared and pid == 50208 else attrs[pid])
        else:
            p = data[obj]
            released = cleared and obj == SCHEDULE
            value = {
                77: CharacterString(p["object-name"]),
                110: ArrayOf(CharacterString)([CharacterString(s) for s in p["state-text"]]),
                81: Boolean(False),
                103: Enumerated(0),
                85: Unsigned(4 if released else p["present-value"]),
                104: Unsigned(p["relinquish-default"]),
                87: array(None) if released else p["priority-array"],
            }[pid]
        await self.response(
            ReadPropertyACK(
                context=request,
                objectIdentifier=request.objectIdentifier,
                propertyIdentifier=request.propertyIdentifier,
                propertyValue=Any(value),
            )
        )

    node.do_ReadPropertyRequest = MethodType(read, node)
    cap = await service.capture(**target, operation_id="fallback-observation-capture")
    options = ClockMonitorReview(
        **target,
        operation_id="review-local-schedule",
        first_instance=2020,
        capture_id=cap["id"],
        snapshot_sha256=cap["snapshot_evidence_sha256"],
        window_probe="clock-30",
        scheduled_reissue_object=SCHEDULE,
        local_unoccupied_module=MOD,
    )
    plan = await review(service, options)
    assert plan["live_review"]["local_fallback"]["module"] == MOD
    if changed:
        attrs[3112] = 0
    req = MonitorApply(
        operation_id="apply-fallback-clock",
        token=plan["token"],
        review_sha256=plan["review_sha256"],
        monitor_confirmed=True,
        application_transfer_confirmed=True,
    )
    reply = await service.apply_reviewed(req, default_edit=False, inline_kind="inline-monitor")
    result = reply["result"]
    if changed:
        assert not result["may_have_applied"] and ("state", "start-restore") not in node.events
        assert "3112" in str(result)
        assert ("state", "end-restore") not in node.events
    else:
        assert result["status"] == "verified", result
        assert node.events.count(("state", "end-restore")) == 1
        assert node.files[3] == expected
        decoded_after = node.decode_image.cache_info()
        assert decoded_after.misses == decoded_before.misses
        assert decoded_after.hits > decoded_before.hits
        report = result["diagnostic_execution"]["network_inputs"]
        assert report["status"] == "owner-check-required", report
        (after,) = report["inputs"]
        assert (
            after["status"] == "cleared"
            and after["present_value"] == 4
            and after["effective"] == "Unoccupied"
        )


@pytest.mark.parametrize("case", ["valid", "command", "default", "label", "quality"])
async def test_separate_override_must_be_uncommanded_and_inactive(case):
    points, attrs, native, _, _ = peer()
    selected = binding(drawing(), ROOT, SCHEDULE, MOD)
    selected["override_input"] = MODE
    points[MODE] = {
        "object-name": "OCC-OVERRIDE",
        "state-text": ["Occupied", "UnOccupied", "Bypass", "Standby", "Not Set"],
        "reliability": 0,
        "out-of-service": False,
        "present-value": 5,
        "priority-array": array(None),
        "relinquish-default": 5,
    }
    if case == "command":
        points[MODE]["priority-array"] = array(2)
    if case == "default":
        points[MODE]["relinquish-default"] = 1
    if case == "label":
        points[MODE]["state-text"][4] = "Standby"
    if case == "quality":
        points[MODE]["reliability"] = 1
    if case == "valid":
        assert (await confirm(native, None, selected, points[SCHEDULE]["priority-array"]))[
            "status"
        ] == "present"
    else:
        with pytest.raises(ValueError, match="separate occupancy"):
            await confirm(native, None, selected, points[SCHEDULE]["priority-array"])
