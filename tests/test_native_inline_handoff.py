"""Command handoff on two exact BACnet inputs. All peers are authored."""

from types import MethodType, SimpleNamespace

import pytest
from bacpypes3.apdu import ReadPropertyACK
from bacpypes3.basetypes import PriorityArray, PriorityValue
from bacpypes3.constructeddata import Any, ArrayOf
from bacpypes3.primitivedata import Boolean, CharacterString, Enumerated, ObjectIdentifier, Unsigned
from bms_tool.moi_identity import MoiIdentity, seal
from bms_tool.native_inline_handoff import check_auto, observe_coordinated_inputs
from bms_tool.native_inline_monitor_transfer import (
    ClockMonitorReview,
    MonitorApply,
    guard_network_commands,
    review,
    validate_review,
)
from bms_tool.native_inputs import archive

from .test_controller_application import encoded, native_record
from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_monitor import ROOT, fixture, observation_peer

SCHEDULE = "multi-state-value,40"
MODE = "multi-state-value,41"
OPTIONS = dict(scheduled_reissue_object=SCHEDULE, auto_reissue_object=MODE)


def original(files=None, *, model="FX-PCV1630-0"):
    files = fixture(model=model) if files is None else files
    image = MoiIdentity(files[3])
    rows = [image.data[x["offset"] : x["end_offset"]] for x in image.records]
    for num, label in [(40, "OCC-SCHEDULE"), (41, "SYSTEM-MODE")]:
        attrs = {
            75: ObjectIdentifier((19, num)),
            32527: CharacterString(f"{ROOT}.19_{num}"),
            2390: CharacterString(label),
            3807: Boolean(True),
            2567: Boolean(True),
            3365: Enumerated(6960 + num),
        }
        rows.append(native_record(528, num, [(pid, encoded(v)) for pid, v in attrs.items()]))
    return {**files, 3: archive(image, rows)}


def array(priority=16, value=6):
    values = [PriorityValue(null=()) for _ in range(16)]
    if priority:
        values[priority - 1] = PriorityValue(unsigned=value)
    return PriorityArray(values)


def point(mode):
    state = 6 if mode else 2
    return {
        "object-name": "SYSTEM-MODE" if mode else "OCC-SCHEDULE",
        "state-text": ["Cool", "Heat", "Fan", "Flush", "Purge", "Auto"]
        if mode
        else ["Occupied", "UnOccupied"],
        "out-of-service": False,
        "reliability": 0,
        "priority-array": array(16 if mode else 15, state),
        "present-value": state,
        "relinquish-default": state,
    }


def read_only():
    identity = {"device": "device,200", "firmware-revision": "6.2.2.6"}
    source = {SCHEDULE: point(False), MODE: point(True)}

    async def read(session, oid, pid):
        return source[oid][pid]

    async def who(session, device):
        assert device == identity["device"]
        return identity.copy(), None

    return source, SimpleNamespace(identity=who, path=SimpleNamespace(_read=read)), identity


def grouped_input_peer(kind="grouped_request"):
    from bms_tool.device_details import DeviceDetails

    source, native, identity = read_only()
    intent = {
        "identity": identity,
        "compilation": {
            "points": dict.fromkeys(
                ("pressure", "duct", "flow", "valve", "damper"), "analog-input,1"
            )
        },
        kind: OPTIONS.copy(),
    }
    calls = []

    async def once(session, oid, prop, index):
        assert index is None
        calls.append((oid, prop))
        return source[oid][prop]

    native.path._guard = lambda session: None
    native.path._read_once = once
    native.path._read = MethodType(DeviceDetails._read, native.path)
    return native, intent, source, calls


@pytest.mark.parametrize("request_key", ["grouped_request", "valve_request"])
async def test_grouped_readback_reports_each_actual_slot(request_key):
    from bms_tool.native_inline_handoff import observe_grouped_inputs

    native, intent, source, calls = grouped_input_peer(request_key)
    source[MODE]["priority-array"] = array(0)
    intent["auto_reissue_object"] = "multi-state-value,900"
    out = await observe_grouped_inputs(native, {}, intent, request_key)
    assert out["read_only"] and out["status"] == "owner-check-required"
    assert [v["status"] for v in out["inputs"]] == ["present", "cleared"]
    assert out["inputs"][1]["present_value"] == out["inputs"][1]["default"] == 6
    assert out["inputs"][1]["active_priorities"] == []
    assert {obj for obj, _ in calls} == {SCHEDULE, MODE}


async def test_grouped_readback_cannot_infer_inputs():
    from bms_tool.native_inline_handoff import observe_grouped_inputs

    native, intent, source, calls = grouped_input_peer()
    intent["grouped_request"] = {}
    out = await observe_grouped_inputs(native, {}, intent, "grouped_request")
    assert out["status"] == "not-coordinated" and out["inputs"] == [] and not calls


@pytest.mark.parametrize("permanent", [False, True])
async def test_grouped_handoff_recovers_only_missed_property_and_clears_budget(permanent):
    from bms_tool.native_inline_handoff import observe_grouped_inputs

    native, intent, _, calls = grouped_input_peer()
    original = native.path._read_once
    count = 0

    async def miss(session, obj, key, index):
        nonlocal count
        if (obj, key) == (MODE, "priority-array"):
            count += 1
            if count == 1 or permanent:
                raise TimeoutError
        return await original(session, obj, key, index)

    native.path._read_once = miss
    session = {"slow_identity_properties": frozenset(), "observation_identity_misses": []}
    before = session.copy()
    out = await observe_grouped_inputs(native, session, intent, "grouped_request")
    assert session == before and calls.count((SCHEDULE, "priority-array")) == 1
    assert count == (3 if permanent else 2)
    assert len(out["missed_reads"]) == count - 1
    assert out["status"] == ("unconfirmed" if permanent else "present")
    assert len(out["inputs"]) == (0 if permanent else 2)


async def test_grouped_handoff_does_not_retry_wrong_name():
    from bms_tool.native_inline_handoff import observe_grouped_inputs

    native, intent, source, calls = grouped_input_peer()
    source[SCHEDULE]["object-name"] = "OTHER"
    out = await observe_grouped_inputs(native, {}, intent, "grouped_request")
    assert out["status"] == "unconfirmed" and not out["inputs"]
    assert calls == [(SCHEDULE, "object-name")] and not out["missed_reads"]


@pytest.mark.parametrize("when", ["opening", "closing"])
async def test_grouped_handoff_checks_both_identities(when):
    from bms_tool.native_inline_handoff import observe_grouped_inputs

    native, intent, _, calls = grouped_input_peer()

    async def changed(session, device):
        if when == "closing" and not calls:
            return intent["identity"].copy(), None
        return {"device": "device,201"}, None

    native.identity = changed
    out = await observe_grouped_inputs(native, {}, intent, "grouped_request")
    assert out["status"] == "unconfirmed" and not out["inputs"] and "identity" in out["error"]
    assert bool(calls) == (when == "closing")


async def test_grouped_inputs_drop_prior_values_on_route_change():
    from bms_tool.native_inline_handoff import observe_grouped_inputs

    native, intent, _, _ = grouped_input_peer()
    session = {"ignored_router_packets": 1}
    with pytest.raises(ValueError, match="route"):
        await observe_grouped_inputs(native, session, intent, "grouped_request")
    assert set(session) == {"ignored_router_packets"}


async def test_grouped_handoff_requires_verified_effective_unoccupied():
    from bms_tool.native_inline_handoff import observe_grouped_inputs

    from .test_native_inline_local_occupancy import MOD, OUT, drawing, peer

    points, attrs, native, identity, _ = peer()
    _, intent, _, _ = grouped_input_peer("valve_request")
    intent["identity"] = identity
    intent["target"] = {"address": "example"}
    intent["backup_id"] = "before"
    intent["compilation"]["root"] = ROOT
    intent["valve_request"] = {
        "scheduled_reissue_object": SCHEDULE,
        "local_unoccupied_module": MOD,
    }
    files = drawing()
    native.storage = SimpleNamespace(
        load=lambda key: ({"target": intent["target"], "identity": identity}, files)
    )
    native.path._guard = lambda session: None
    points[SCHEDULE].update({"present-value": 4, "priority-array": array(None)})
    attrs[50208] = 3
    report = await observe_grouped_inputs(native, {}, intent, "valve_request")
    assert report["status"] == "owner-check-required"
    (row,) = report["inputs"]
    assert row["status"] == "cleared" and row["effective"] == "Unoccupied"
    points[OUT]["present-value"] = 1
    report = await observe_grouped_inputs(native, {}, intent, "valve_request")
    assert not report["inputs"] and report["status"] == "unconfirmed"


async def test_grouped_input_selection_rejects_duplicate_objects():
    from bms_tool.native_inline_handoff import observe_grouped_inputs

    native, intent, _, calls = grouped_input_peer()
    intent["grouped_request"]["auto_reissue_object"] = SCHEDULE
    with pytest.raises(ValueError, match="distinct"):
        await observe_grouped_inputs(native, {}, intent, "grouped_request")
    assert not calls


async def test_handoff_needs_distinct_local_inputs_and_auto_fallback():
    files = original()
    source, native, identity = read_only()
    options = SimpleNamespace(**OPTIONS)
    await guard_network_commands(native, None, identity, files, ROOT, options)
    for update in [
        {"scheduled_reissue_object": None},
        {"scheduled_reissue_object": MODE},
        {"auto_reissue_object": SCHEDULE},
        {"auto_reissue_object": "multi-state-value,53"},
        {"sample_register": True},
        {"window_probe": "airflow-edge"},
        {"auto_reissue_object": None},
    ]:
        with pytest.raises(ValueError):
            await guard_network_commands(
                native, None, identity, files, ROOT, SimpleNamespace(**{**OPTIONS, **update})
            )
    identity["firmware-revision"] = "6.2.0.1054"
    with pytest.raises(ValueError):
        await guard_network_commands(native, None, identity, files, ROOT, options)
    for k, v in [
        ("state-text", ["Auto"]),
        ("state-text", [*["Empty"] * 5, "Flush"]),
        ("present-value", 1),
        ("relinquish-default", 1),
        ("out-of-service", True),
        ("reliability", 1),
        ("priority-array", array(16, 5)),
        ("priority-array", array(15)),
        ("priority-array", list(array())[:15]),
        ("priority-array", array(0)),
    ]:
        target = source[MODE]
        keep = target[k]
        target[k] = v
        with pytest.raises(ValueError):
            await check_auto(native, None, MODE, "SYSTEM-MODE", target["priority-array"])
        target[k] = keep
    changed = array()
    changed[7] = PriorityValue(unsigned=6)
    with pytest.raises(ValueError):
        await check_auto(native, None, MODE, "SYSTEM-MODE", changed)


@pytest.mark.parametrize("model", ["MS-VMA1630-0", "FX-PCV1630-0"])
async def test_parallel_handoff_uses_distinct_existing_auto_and_schedule_commands(model):
    from bms_tool import native_inline_grouped as observation
    from bms_tool import native_inline_grouped_valve as valve

    files = original(model=model)
    source, native, identity = read_only()
    identity.update({"firmware-revision": "6.2.0.1054", "model-name": model})
    args = (native, None, identity, files, ROOT)
    options = dict(**OPTIONS, parallel_fan=True)
    for phase in (observation, valve):
        await phase.guard_network_commands(*args, SimpleNamespace(**options))
        for change in (
            {"parallel_fan": False},
            {"sample_register": True},
            {"local_unoccupied_module": "other"},
            {"scheduled_reissue_object": None},
            {"auto_reissue_object": SCHEDULE},
            {"auto_reissue_object": None},
        ):
            with pytest.raises(ValueError):
                await phase.guard_network_commands(*args, SimpleNamespace(**{**options, **change}))
        for key, value in (
            ("priority-array", array(15, 6)),
            ("priority-array", array(0)),
            ("relinquish-default", 1),
            ("present-value", 1),
            ("state-text", ["Empty"] * 6),
        ):
            source[MODE][key] = value
            with pytest.raises(ValueError):
                await phase.guard_network_commands(*args, SimpleNamespace(**options))
            source[MODE] = point(True)
    with pytest.raises(ValueError):
        await guard_network_commands(*args, SimpleNamespace(**options, window_probe="clock-30"))
    identity["firmware-revision"] = "unknown"
    with pytest.raises(ValueError):
        await observation.guard_network_commands(*args, SimpleNamespace(**options))


async def test_report_requires_identity_and_does_not_equate_a_default_with_a_command():
    source, native, identity = read_only()
    intent = {"identity": identity.copy(), **OPTIONS}
    assert (await observe_coordinated_inputs(native, None, intent))["status"] == "present"
    source[MODE]["priority-array"] = array(0)
    source[SCHEDULE]["priority-array"] = array(9, 2)
    out = await observe_coordinated_inputs(native, None, intent)
    assert [r["status"] for r in out["inputs"]] == ["changed", "cleared"]
    assert out["read_only"] and out["status"] == "owner-check-required"
    source[MODE]["present-value"] = 2
    out = await observe_coordinated_inputs(native, None, intent)
    assert out["inputs"][1]["status"] == "changed"
    identity["firmware-revision"] = "other"
    out = await observe_coordinated_inputs(native, None, intent)
    assert out["status"] == "unconfirmed" and not out["inputs"]
    source[MODE]["priority-array"] = []
    assert (await observe_coordinated_inputs(native, None, intent))["status"] == "unconfirmed"


def peer_sources(
    peer,
    *,
    files=None,
    model="FX-PCV1630-0",
    first_instance=100,
    allocated_count=26,
    firmware="6.2.2.6",
):
    observation_peer(
        peer,
        "",
        firmware=firmware,
        first_instance=first_instance,
        model=model,
        allocated_count=allocated_count,
    )
    peer.files = original(files, model=model)
    delegate = peer.do_ReadPropertyRequest
    peer.extra_command = False

    async def read(self, request):
        obj = request.objectIdentifier
        key = str(obj)
        if key not in (SCHEDULE, MODE):
            return await delegate(request)
        mode = key == MODE
        data = point(mode)
        priorities = data["priority-array"]
        if ("state", "end-restore") in self.events and not getattr(self, "owners_present", False):
            priorities = array(0)
        elif self.extra_command and mode:
            priorities[12] = PriorityValue(unsigned=6)
        atom = {
            77: CharacterString(data["object-name"]),
            110: ArrayOf(CharacterString)([CharacterString(x) for x in data["state-text"]]),
            81: Boolean(False),
            103: Enumerated(0),
            85: Unsigned(data["present-value"]),
            104: Unsigned(data["relinquish-default"]),
            87: priorities,
        }[int(request.propertyIdentifier)]
        await self.response(
            ReadPropertyACK(
                context=request,
                objectIdentifier=obj,
                propertyIdentifier=request.propertyIdentifier,
                propertyValue=Any(atom),
            )
        )

    peer.do_ReadPropertyRequest = MethodType(read, peer)


async def test_udp_parallel_handoff_rechecks_both_grouped_requests(native_link):
    from bms_tool import native_inline_grouped as observation
    from bms_tool import native_inline_grouped_valve as valve

    peer, _, _, service, target = native_link
    peer_sources(peer, model="MS-VMA1630-0", firmware="6.2.0.1054")
    cap = await service.capture(**target, operation_id="paired-parallel-capture")
    capture_events = list(peer.events)
    assert capture_events[-1] == ("state", "end-backup")
    common = dict(
        **target,
        **OPTIONS,
        parallel_fan=True,
        capture_id=cap["id"],
        snapshot_sha256=cap["snapshot_evidence_sha256"],
        operation_id="paired-parallel-review",
    )
    calc = observation.GroupedReview(
        **common,
        first_instance=100,
        draft_review_sha256="a" * 64,
        combined_observation=True,
        sampling="alternating-pulses",
    )
    control = valve.ValveReview(
        **common,
        observation_receipt_id=cap["id"],
        observation_sha256="b" * 64,
        control_draft_sha256="c" * 64,
    )
    files = service.storage.load(cap["id"])[1]
    for phase, options in ((observation, calc), (valve, control)):
        async with service.path._path(options) as session:
            args = (service, session, cap["identity"], files, ROOT, options)
            peer.extra_command = False
            await phase.guard_network_commands(*args)
            peer.extra_command = True
            with pytest.raises(ValueError, match="Auto"):
                await phase.guard_network_commands(*args)
    assert peer.events == capture_events


@pytest.mark.parametrize("changed", [False, True])
async def test_udp_second_release_handoff_is_bound_and_observed(native_link, changed):
    peer, _, _, service, target = native_link
    peer_sources(peer)
    cap = await service.capture(**target, operation_id="paired-clock-source")
    options = ClockMonitorReview(
        **target,
        **OPTIONS,
        capture_id=cap["id"],
        snapshot_sha256=cap["snapshot_evidence_sha256"],
        first_instance=100,
        operation_id="paired-clock-review",
    )
    plan = await review(service, options)
    assert plan["scheduled_reissue_object"] == SCHEDULE and plan["auto_reissue_object"] == MODE
    body = {k: v for k, v in plan.items() if k not in ("token", "review_sha256")}
    with pytest.raises(ValueError, match="review has changed"):
        validate_review(
            {
                "body": body,
                "digest": seal(body),
                "options": options.model_copy(update={"auto_reissue_object": None}),
            }
        )
    peer.extra_command = changed
    result = await service.apply_reviewed(
        MonitorApply(
            operation_id="paired-clock-apply",
            token=plan["token"],
            review_sha256=plan["review_sha256"],
            monitor_confirmed=True,
            application_transfer_confirmed=True,
        ),
        default_edit=False,
        inline_kind="inline-monitor",
    )
    assert not result["pending"]
    if changed:
        assert result["result"]["status"] == "not_sent"
        assert ("state", "start-restore") not in peer.events
        assert "SYSTEM-MODE" in str(result["result"]["errors"]) or "Auto input" in str(
            result["result"]["errors"]
        )
    else:
        assert result["result"]["status"] == "verified"
        assert result["intent"]["auto_reissue_object"] == MODE
        report = result["result"]["diagnostic_execution"]["network_inputs"]
        assert report["read_only"] and report["status"] == "owner-check-required"
        assert [r["status"] for r in report["inputs"]] == ["cleared", "cleared"]
        assert peer.events.count(("state", "start-restore")) == 1
