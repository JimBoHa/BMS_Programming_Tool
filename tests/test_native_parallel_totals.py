"""Independent fan runtime checks on a retained drawing and an owned BACnet peer."""

import struct
from types import MethodType

import httpx
import pytest
from bacpypes3.apdu import ReadPropertyACK
from bacpypes3.constructeddata import Any
from bacpypes3.primitivedata import Enumerated, Unsigned
from bms_tool import native_parallel_totals as totals
from bms_tool.moi_identity import seal
from bms_tool.mstp import header_crc
from bms_tool.native_applications import native_application_router
from fastapi import FastAPI

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_grouped import capture, joined
from .test_native_parallel_observation import prepare
from .test_native_parallel_reheat import sample


def files(omit=None, model="FX-PCV1630-0"):
    data = sample(model, source=joined).copy()
    for cid, kind, instance, count, elapsed in ((239, 4, 813, 12, 470), (242, 3, 812, 14, 466)):
        for pid, value in ((15, count), (33, elapsed)):
            if omit == (cid, pid):
                continue
            data[11] += struct.pack(
                ">HIHBBHHH", 16, kind << 22 | instance, pid, 0x6F, 2, cid, len(data[12]), 0
            )
            raw = value.to_bytes(4, "big")
            data[12] += raw + bytes([header_crc(raw) ^ 255])
    return data


async def target_with_counter(
    native_link, *, omit=None, model="FX-PCV1630-0", release="6.2.0.1054"
):
    peer, _, _, service, target = native_link
    prepare(peer)
    peer.files = files(omit, model)
    peer.metadata.update({"model-name": model, "firmware-revision": release})
    peer.decode_image(peer.files[3])
    source = await capture(service, target, "fan-counters")
    before = peer.do_ReadPropertyRequest
    seen = []
    returned = {(3, 15): [14], (3, 33): [466], (4, 15): [12], (4, 33): [470]}

    async def reply(self, req):
        kind, instance = map(int, req.objectIdentifier)
        key = kind, int(req.propertyIdentifier)
        if (kind, instance) not in ((3, 812), (4, 813)) or key not in returned:
            return await before(req)
        trace = returned[key]
        value = trace[0] if len(trace) == 1 else trace.pop(0)
        seen.append(key)
        await self.response(
            ReadPropertyACK(
                context=req,
                objectIdentifier=req.objectIdentifier,
                propertyIdentifier=req.propertyIdentifier,
                propertyValue=Any(Unsigned(value)),
            )
        )

    peer.do_ReadPropertyRequest = MethodType(reply, peer)
    peer.events.clear()
    options = totals.FanTotalsReview(**target, **source, operation_id="read-saved-fan-totals")
    return peer, service, options, returned, seen


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "command,current,status",
    [
        ((12, 470), (14, 466), "matched"),
        ((14, 610), (16, 603), "live_ahead"),
        ((13, 610), (15, 603), "diverged"),
        ((14, 610), (18, 603), "diverged"),
        ((10, 300), (12, 302), "diverged"),
        ((12, 500), (14, 466), "diverged"),
        ((14, 470), (16, 603), "diverged"),
    ],
)
async def test_read_two_passes_without_backup_or_write(native_link, command, current, status):
    peer, service, opts, values, seen = await target_with_counter(native_link)
    for kind, pair in [(4, command), (3, current)]:
        values[kind, 15] = [pair[0]]
        values[kind, 33] = [pair[1]]
    old = peer.files.copy()
    app = FastAPI()
    app.include_router(native_application_router(service))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as c:
        path = "/api/bacnet/controller/native-application/inline-monitor/fan-totals/review"
        result = (await c.post(path, json=opts.model_dump())).raise_for_status().json()
        rejected = await c.post(path, json={**opts.model_dump(), "apply": True})
    assert rejected.status_code == 422
    assert result["status"] == status and result["device_writes"] == 0
    assert not result["authorizes_transfer"] and "token" not in result
    assert result["snapshot_sha256"] == opts.snapshot_sha256
    assert result["points"]["fan_status"]["object"] == "binary-input,812"
    assert result["points"]["fan_command"]["saved"] == {"changes": 12, "seconds": 470}
    assert result["points"]["fan_status"]["live"]["seconds"] == current[1]
    assert result["points"]["fan_command"]["delta"]["seconds"] == command[1] - 470
    assert result["samples"][0] == result["samples"][1]
    assert result["evidence_sha256"] == seal(
        {k: v for k, v in result.items() if k != "evidence_sha256"}
    )
    assert len(seen) == 8 and all(seen.count(k) == 2 for k in values)
    assert not peer.events and old == peer.files and not service.plans and not service.active


@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["MS-VMA1630-0", "FX-PCV1630-0"])
@pytest.mark.parametrize("release", ["6.2.0.1054", "6.2.2.6"])
async def test_total_review_is_tied_to_the_selected_controller(native_link, model, release):
    peer, service, opts, _, _ = await target_with_counter(native_link, model=model, release=release)
    result = await totals.review(service, opts)
    assert result["identity"]["model-name"] == model
    assert result["identity"]["firmware-revision"] == release
    assert result["status"] == "matched" and not peer.events


@pytest.mark.asyncio
async def test_one_changed_value_never_becomes_a_match(native_link):
    peer, service, opts, values, _ = await target_with_counter(native_link)
    values[3, 33] = [465, 466]
    result = await totals.review(service, opts)
    assert result["status"] == "unstable"
    assert result["samples"][0] != result["samples"][1] and not result["authorizes_transfer"]
    assert not peer.events and not service.plans


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", [(239, 15), (239, 33), (242, 15), (242, 33)])
async def test_all_four_saved_fields_are_required(native_link, missing):
    peer, service, opts, _, seen = await target_with_counter(native_link, omit=missing)
    with pytest.raises(ValueError, match="saved fan"):
        await totals.review(service, opts)
    assert not peer.events and not seen and not service.plans


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["capture", "target", "firmware", "command", "proof", "relay"])
async def test_no_result_on_ambiguous_identity_or_wiring(native_link, bad):
    peer, service, opts, _, seen = await target_with_counter(native_link)
    if bad == "target":
        opts = opts.model_copy(update={"device": "device,91"})
    elif bad == "capture":
        opts = opts.model_copy(update={"snapshot_sha256": "0" * 64})
    elif bad == "firmware":
        peer.metadata["firmware-revision"] = "different-release"
    else:
        key = {"command": (4, 85), "proof": (3, 85), "relay": (4, 518)}[bad]
        peer.changes[key] = Enumerated(1)
    with pytest.raises(ValueError):
        await totals.review(service, opts)
    assert not peer.events and not seen and not service.plans and not service.active


@pytest.mark.asyncio
@pytest.mark.parametrize("lost", [1, 2, 3])
async def test_bounded_recheck_on_a_missing_elapsed_reply(native_link, monkeypatch, lost):
    from .test_native_observation_file import lose_file_reply

    peer, service, opts, _, _ = await target_with_counter(native_link)
    normal = peer.do_ReadPropertyRequest
    invokes = []

    async def read(req):
        if int(req.objectIdentifier[0]) == 3 and int(req.propertyIdentifier) == 33:
            invokes.append(req.apduInvokeID)
            if len(invokes) <= lost:
                return await lose_file_reply(peer, monkeypatch, normal, req)
        return await normal(req)

    monkeypatch.setattr(peer, "do_ReadPropertyRequest", read)
    if lost > 2:
        with pytest.raises(ValueError, match="preflight is incomplete"):
            await totals.review(service, opts)
        assert len(invokes) == 3
    else:
        result = await totals.review(service, opts)
        assert result["status"] == "matched" and len(result["missed_reads"]) == lost
        assert all(
            m["property"] == 33 and m["object"] == "binary-input,812"
            for m in result["missed_reads"]
        )
        assert len(invokes) == lost + 2
    assert len(invokes) == len(set(invokes))
    assert not peer.events and not service.active and not service.plans


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["command", "proof", "identity"])
async def test_final_station_read_detects_change_during_sampling(native_link, monkeypatch, change):
    peer, service, opts, _, seen = await target_with_counter(native_link)
    normal = peer.do_ReadPropertyRequest

    async def read(req):
        await normal(req)
        if len(seen) == 8:
            if change == "identity":
                peer.metadata["firmware-revision"] = "changed"
            else:
                peer.changes[(3 if change == "proof" else 4, 85)] = Enumerated(1)

    monkeypatch.setattr(peer, "do_ReadPropertyRequest", read)
    with pytest.raises(ValueError):
        await totals.review(service, opts)
    assert len(seen) == 8 and not peer.events and not service.plans


def test_counter_retry_policy_does_not_extend_other_scopes():
    from bms_tool import native_preflight_reads as preflight

    session = {}
    for phase in ("application", preflight.FAN_TOTALS):
        with preflight.scope(session, phase, []):
            for pid in (15, 33):
                assert preflight.atomic_property(session, pid) == (phase == preflight.FAN_TOTALS)
            assert preflight.atomic_property(session, 81)
            assert not preflight.atomic_property(session, 87)
    assert not preflight.atomic_property(session, 33)
