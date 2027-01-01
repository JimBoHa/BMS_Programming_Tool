"""Operator command ownership and independently observed input state."""

from types import MethodType

import pytest
from bacpypes3.apdu import ReadPropertyACK
from bacpypes3.basetypes import PriorityValue
from bacpypes3.constructeddata import Any
from bacpypes3.primitivedata import Boolean, CharacterString, Enumerated, ObjectIdentifier, Real
from bms_tool import native_heating_flow_handoff as flow
from bms_tool import native_inline_grouped as calculation
from bms_tool import native_inline_grouped_valve as valve
from bms_tool.moi_identity import MoiIdentity
from bms_tool.native_inline_handoff import observe_grouped_inputs
from bms_tool.native_inputs import archive

from .test_controller_application import encoded, native_record
from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_handoff import (
    MODE,
    SCHEDULE,
    array,
    grouped_input_peer,
    original,
    peer_sources,
    read_only,
)
from .test_native_inline_monitor import ROOT

FLOW = "analog-value,43"
MODEL = "MS-VMA1630-0"
HOLD = dict(object=FLOW, operator_cfm=175.0, default_cfm=300.0)


def request_pair(**change):
    shared = dict(
        address="11:2",
        router="192.0.2.2",
        dnet=11,
        device="device,200",
        capture_id="a" * 32,
        snapshot_sha256="b" * 64,
        operation_id="owner-selection",
        parallel_fan=True,
        fan_history_binding_sha256="a" * 64,
        scheduled_reissue_object=SCHEDULE,
        slow_routed_transfer=True,
        heating_flow_hold=HOLD,
    )
    shared.update(change)
    binding = shared.pop("fan_history_binding_sha256")
    return (
        calculation.GroupedReview(
            fan_history_binding_sha256=binding,
            **shared,
            combined_observation=True,
            heat_proof="fan-status",
            first_instance=100,
            draft_review_sha256="d" * 64,
            sampling="alternating-pulses",
        ),
        valve.ValveReview(
            **shared,
            routed_valve_reads=True,
            observation_receipt_id="c" * 32,
            observation_sha256="c" * 64,
            control_draft_sha256="d" * 64,
        ),
    )


def add_flow(files, name=flow.NAME, units=84):
    image = MoiIdentity(files[3])
    rows = [image.data[r["offset"] : r["end_offset"]] for r in image.records]
    attrs = {
        75: ObjectIdentifier((2, 43)),
        32527: CharacterString(f"{ROOT}.2_43"),
        2390: CharacterString(name),
        3807: Boolean(True),
        2567: Boolean(True),
        117: Enumerated(units),
    }
    rows.append(native_record(526, 43, [(pid, encoded(v)) for pid, v in attrs.items()]))
    return {**files, 3: archive(image, rows)}


def point():
    slots = array(0)
    slots[7] = PriorityValue(real=175.0)
    return {
        "object-name": flow.NAME,
        "priority-array": slots,
        "present-value": 175.0,
        "relinquish-default": 300.0,
        "reliability": 0,
        "out-of-service": False,
        "units": 84,
    }


def test_receipts_preserve_opt_in_and_owner_confirmation():
    first, second = request_pair()
    none = request_pair(heating_flow_hold=None)
    for module, requested, plain in zip((calculation, valve), (first, second), none, strict=True):
        (bound,) = module.receipt_fields(requested).values()
        assert bound["heating_flow_hold"] == HOLD
        (legacy,) = module.receipt_fields(plain).values()
        assert "heating_flow_hold" not in legacy
        assert "175" in flow.warning(requested) and "300" in flow.warning(requested)
        flow.confirm(requested, True)
        flow.confirm(plain, False)
        with pytest.raises(ValueError):
            flow.confirm(requested, False)
        with pytest.raises(ValueError):
            flow.confirm(plain, True)
    graph = {"heat_proof": "fan-status", "fan_history": {"status": "matched"}}
    src = calculation.receipt_fields(first)["grouped_request"]
    flow.match_observation(second, src, graph)
    for req in (
        dict(src, heating_flow_hold=None),
        dict(src, scheduled_reissue_object=MODE),
        dict(src, heating_flow_hold=dict(HOLD, operator_cfm=170.0)),
    ):
        with pytest.raises(ValueError):
            flow.match_observation(second, req, graph)
    with pytest.raises(ValueError):
        flow.match_observation(none[1], src, graph)
    with pytest.raises(ValueError):
        flow.match_observation(second, src, {"heat_proof": "fan-command"})


@pytest.mark.parametrize(
    "change",
    [
        dict(object="analog-output,10"),
        dict(object="analog-value,4194303"),
        dict(operator_cfm=True),
        dict(operator_cfm=301.0),
        dict(default_cfm=175.0),
        dict(priority=9),
        dict(operator_cfm=0),
        dict(operator_cfm="175"),
        dict(default_cfm=float("nan")),
    ],
)
def test_rejects_other_hold_types(change):
    with pytest.raises(ValueError):
        request_pair(heating_flow_hold={**HOLD, **change})


@pytest.mark.parametrize(
    "change",
    [
        dict(scheduled_reissue_object=None),
        dict(auto_reissue_object=MODE),
        dict(dnet=None, router=None),
        dict(slow_routed_transfer=False),
        dict(fan_history_binding_sha256=None),
    ],
)
def test_requires_coordination(change):
    with pytest.raises(ValueError):
        request_pair(**change)


@pytest.mark.parametrize("key", ["grouped_request", "valve_request"])
async def test_readback_distinguishes_lost_changed_and_matching_hold(key):
    native, intent, source, calls = grouped_input_peer(key)
    intent[key] = {"scheduled_reissue_object": SCHEDULE, "heating_flow_hold": HOLD}
    intent["heating_flow_owner_confirmed"] = True
    for status in ("present", "cleared", "changed", "competing"):
        source[FLOW] = p = point()
        if status == "cleared":
            p["priority-array"] = array(0)
            p["present-value"] = p["relinquish-default"]
        elif status == "changed":
            p["relinquish-default"] = 320
        elif status == "competing":
            p["priority-array"][9] = PriorityValue(real=175)
        out = await observe_grouped_inputs(native, {}, intent, key)
        assert out["read_only"] and out["inputs"][-1]["status"] == (
            "changed" if status == "competing" else status
        )
        assert out["status"] == ("present" if status == "present" else "owner-check-required")
    assert set(x for x, _ in calls) == {SCHEDULE, FLOW}
    intent["heating_flow_owner_confirmed"] = False
    with pytest.raises(ValueError):
        await observe_grouped_inputs(native, {}, intent, key)


async def test_guard_checks_name_units_profile_all_slots_and_default():
    files = original(model=MODEL)
    source, native, identity = read_only()
    identity.update({"model-name": MODEL, "firmware-revision": "6.2.0.1054"})
    source[MODE]["priority-array"] = array(0)
    source[FLOW] = point()
    ok = add_flow(files)
    for phase, opts in zip((calculation, valve), request_pair(), strict=True):

        async def guard(image=ok, opt=opts, phase=phase):
            await phase.guard_network_commands(native, None, identity, image, ROOT, opt)

        await guard()
        for wrong in (files, add_flow(files, name="OTHER"), add_flow(files, units=0)):
            with pytest.raises(ValueError):
                await guard(wrong)
        with pytest.raises(ValueError):
            await guard(opt=opts.model_copy(update={"heating_flow_hold": None}))
        for k, v in (
            ("object-name", "OTHER"),
            ("units", 0),
            ("out-of-service", True),
            ("reliability", 1),
            ("relinquish-default", 299),
            ("present-value", 176),
            ("priority-array", array(0)),
            ("priority-array", array(8, 175)),
            ("priority-array", list(array(0))[:-1]),
        ):
            source[FLOW][k] = v
            with pytest.raises(ValueError):
                await guard()
            source[FLOW] = point()
        source[MODE]["priority-array"] = array(16)
        with pytest.raises(ValueError):
            await guard()
        source[MODE]["priority-array"] = array(0)
        identity["model-name"] = "FX-PCV1630-0"
        with pytest.raises(ValueError):
            await guard()
        identity["model-name"] = MODEL


async def test_authored_udp_peer_checks_real_priority_value_in_both_phases(native_link):
    from bms_tool.device_details import DeviceDetailsRequest

    peer, _, _, service, target = native_link
    peer_sources(peer, model=MODEL, firmware="6.2.0.1054")
    peer.files = add_flow(peer.files)
    previous = peer.do_ReadPropertyRequest
    held = point()

    async def read(self, request):
        obj = request.objectIdentifier
        pid = int(request.propertyIdentifier)
        if str(obj) == MODE and pid == 87:
            atom = array(0)
        elif str(obj) == FLOW:
            atom = {
                77: CharacterString(held["object-name"]),
                81: Boolean(False),
                103: Enumerated(0),
                117: Enumerated(84),
                85: Real(held["present-value"]),
                104: Real(held["relinquish-default"]),
                87: held["priority-array"],
            }[pid]
        else:
            return await previous(request)
        await self.response(
            ReadPropertyACK(
                context=request,
                objectIdentifier=obj,
                propertyIdentifier=request.propertyIdentifier,
                propertyValue=Any(atom),
            )
        )

    peer.do_ReadPropertyRequest = MethodType(read, peer)
    cap = await service.capture(**target, operation_id="review-held-flow")
    events = list(peer.events)
    files = service.storage.load(cap["id"])[1]
    # Exercise on-wire property decoding on the local peer. No routed writes.
    async with service.path._path(DeviceDetailsRequest(**target)) as session:
        for phase, selection in zip((calculation, valve), request_pair(), strict=True):
            args = (service, session, cap["identity"], files, ROOT, selection)
            await phase.guard_network_commands(*args)
            held["priority-array"][7] = PriorityValue(real=172)
            with pytest.raises(ValueError, match="priority 8"):
                await phase.guard_network_commands(*args)
            held.update(point())
    assert peer.events == events


async def test_slot_changes_while_checking_effective_value():
    _, native, _ = read_only()
    data = point()

    async def read(session, oid, prop):
        assert oid == FLOW
        if prop == "present-value":
            data["priority-array"][7] = PriorityValue(real=176)
        return data[prop]

    native.path._read = read
    with pytest.raises(ValueError, match="changed during inspection"):
        await flow.inspect(native, None, flow.HeatingFlowHold(**HOLD))
