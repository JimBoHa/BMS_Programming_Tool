"""Clock checks use a local authored BACnet peer and an isolated Studio profile."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from bacpypes3.apdu import ReadPropertyACK
from bacpypes3.basetypes import ServicesSupported
from bacpypes3.constructeddata import Any
from bacpypes3.primitivedata import Boolean, Date, Integer, Time
from bms_tool.native_applications import NativeCapture
from bms_tool.native_startup_clock import _comparison, _date, _wall_clock, inspect_clock
from pydantic import ValidationError

from .test_native_applications import NativePeer
from .test_native_applications import native_link as native_link


def compare(delta=0, *, daylight=False, west=300, gap=0.1, elapsed=0.1):
    before = datetime(2026, 1, 1, 1, 5, tzinfo=UTC)
    wall = before.replace(tzinfo=None) - timedelta(minutes=west) + timedelta(seconds=delta)
    return _comparison(
        wall, Integer(west), Boolean(daylight), before, before + timedelta(seconds=gap), elapsed
    )


@pytest.mark.parametrize("west", [-570, 0, 300])
def test_reference_preserves_day_rollover_and_offset_sign(west):
    assert compare(3, west=west) == ("within-tolerance", [2.9, 3])
    assert compare(-90, west=west) == ("outside-tolerance", [-90.1, -90])
    assert compare(60.05, west=west)[0] == "uncertain-at-boundary"
    assert compare(daylight=True, west=west) == ("daylight-adjustment-unknown", None)


@pytest.mark.parametrize("options", [{"gap": -1}, {"gap": 15}, {"elapsed": 1}, {"west": 2000}])
def test_bad_time_reference(options):
    with pytest.raises(ValueError):
        compare(**options)


@pytest.mark.parametrize("value", [Date((70, 1, 1, 1)), Date((255, 1, 1, 4)), "today"])
def test_partial_or_ambiguous_date(value):
    with pytest.raises(ValueError):
        _date(value)


def test_hundredths_and_wildcard():
    day = _date(Date((70, 1, 1, 4)))
    assert _wall_clock(day, Time((23, 59, 59, 23))).microsecond == 230000
    with pytest.raises(ValueError):
        _wall_clock(day, Time((23, 59, 59, 255)))


@pytest.mark.parametrize(
    "change", ["none", "slow", "midnight", "zone", "identity", "status", "wrong-device"]
)
async def test_udp_read_only_clock(native_link, monkeypatch, change):
    peer, _, _, native, target = native_link
    reads = []
    flags = ServicesSupported([0] * 49)
    flags[32] = 1
    flags[36] = 0
    props = {
        "utc-offset": Integer(300),
        "daylight-savings-status": Boolean(False),
        "local-date": Date((70, 1, 1, 4)),
        "local-time": Time((0, 1, 23, 45)),
        "protocol-services-supported": flags,
    }
    previous = NativePeer.do_ReadPropertyRequest

    async def respond(self, request):
        name = str(request.propertyIdentifier)
        reads.append(name)
        if change == "slow" and name in {"local-time", "object-identifier"}:
            await asyncio.sleep(0.16)
        if name not in props:
            return await previous(self, request)
        item = props[name]
        if name == "local-time":
            if change == "midnight":
                props["local-date"] = Date((70, 1, 2, 5))
            elif change == "zone":
                props["utc-offset"] = Integer(0)
            elif change == "identity":
                self.metadata["firmware-revision"] = "other"
            elif change == "status":
                self.metadata["system-status"] = 3
        await self.response(
            ReadPropertyACK(
                context=request,
                objectIdentifier=request.objectIdentifier,
                propertyIdentifier=request.propertyIdentifier,
                propertyValue=Any(item),
            )
        )

    monkeypatch.setattr(NativePeer, "do_ReadPropertyRequest", respond)
    args = {**target, "operation_id": "check-authored-clock"}
    with pytest.raises(ValidationError):
        NativeCapture(**args, local_time="00:01:23")
    if change == "wrong-device":
        args["device"] = "device,4194301"
    if change in ("none", "slow"):
        got = await inspect_clock(native, NativeCapture(**args))
        assert got["identity"]["device"] == target["device"] and got["read_only"]
        assert got["controller_local"] == "1970-01-01T00:01:23.450"
        assert got["advertised_services"] == {"local_time_sync": True, "utc_time_sync": False}
        assert got["status"] == "startup-epoch"
        assert not got["authorizes_transfer"] and not got["application_execution_verified"]
        assert reads.count("local-date") == 2 and reads.count("object-identifier") == 2
        assert reads.count("local-time") == 1
        assert native.path.timeout == 0.1
        async with native.path._path(NativeCapture(**args)) as path:
            assert "slow_identity_properties" not in path
    else:
        with pytest.raises(ValueError):
            await inspect_clock(native, NativeCapture(**args))
    assert peer.events == [] and native.active is None and not native.has_pending()


def test_calendar_epoch_is_visible_even_when_daylight_adjustment_is_unknown():
    now = datetime(2026, 7, 1, tzinfo=UTC)
    assert _comparison(datetime(1970, 1, 1), Integer(0), Boolean(True), now, now, 0) == (
        "startup-epoch",
        None,
    )


async def test_clock_requires_session_and_explicit_target(native_link, tmp_path):
    import httpx
    from bms_tool.app import create_app

    *_, target = native_link
    app = create_app(tmp_path / "disconnected")
    url = "/api/bacnet/controller/native-application/startup-clock/inspect"
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client,
    ):
        body = {**target, "operation_id": "clock-inspection"}
        assert (await client.post(url, json=body)).status_code == 403
        headers = {"X-Studio-Token": (await client.get("/api/session")).json()["token"]}
        for extra in ({"device": "device,4194303"}, {"address": "*"}, {"apply": True}, {"dnet": 2}):
            reply = await client.post(url, headers=headers, json={**body, **extra})
            assert reply.status_code == 422
        response = await client.post(url, headers=headers, json=body)
        assert response.status_code == 422 and "connect" in response.text.lower()
        assert (await client.get("/api/session")).json()["field_network_open"] is False
        assert not app.state.native_applications.storage.receipts()
