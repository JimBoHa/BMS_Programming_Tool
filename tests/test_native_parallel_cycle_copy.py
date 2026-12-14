"""Reopen isolated application copies and challenge every measured fan field."""

import httpx
import pytest
from bms_tool import native_parallel_cycle_copy as copies
from bms_tool import native_parallel_totals as totals
from bms_tool.moi_identity import MoiIdentity, sha
from bms_tool.native_applications import native_application_router
from bms_tool.native_snapshot_restore import merged, records, value_bytes
from fastapi import FastAPI

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_parallel_totals import files, target_with_counter


def advance(values, count=2, seconds=144):
    for kind, prop in values:
        values[kind, prop] = [values[kind, prop][-1] + (count if prop == 15 else seconds)]


def verify(original, blob, expected):
    a, b = merged(original)[1], MoiIdentity(blob)
    assert (a.instance, a.summary()["name"]) == (b.instance, b.summary()["name"])
    left, right = records(a), records(b)
    assert list(left) == list(right)
    changed = {}
    for key, x in left.items():
        y = right[key]
        assert x["properties"].keys() == y["properties"].keys()
        for pid in x["properties"]:
            if value_bytes(a, x, pid) != value_bytes(b, y, pid):
                changed[key >> 22, key & 0x3FFFFF, pid] = b.reader.scalar(y, pid)
    assert changed == {
        (cls, inst, pid): expected[kind, pid][-1]
        for cls, inst, kind in ((239, 813, 4), (242, 812, 3))
        for pid in (15, 33)
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["MS-VMA1630-0", "FX-PCV1630-0"])
@pytest.mark.parametrize("release", ["6.2.0.1054", "6.2.2.6"])
async def test_copy_only_from_a_new_identical_pair(native_link, model, release):
    peer, service, options, values, seen = await target_with_counter(
        native_link, model=model, release=release
    )
    advance(values, 300, 70000)
    before = peer.files.copy()
    original = service.storage.load(options.capture_id)
    api = FastAPI()
    api.include_router(native_application_router(service))
    base = "/api/bacnet/controller/native-application/inline-monitor/fan-totals"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api), base_url="http://testserver"
    ) as client:
        args = options.model_dump()
        result = (await client.post(base + "/review", json=args)).raise_for_status().json()
        assert result["status"] == "live_ahead" and not result["authorizes_transfer"]
        args.update(
            operation_id="copy-live-history", copy_binding_sha256=result["copy_binding_sha256"]
        )
        for field in ("samples", "points", "apply"):
            assert (
                await client.post(base + "/copy", json={**args, field: True})
            ).status_code == 422
        resp = (await client.post(base + "/copy", json=args)).raise_for_status()
    assert resp.headers["X-Application-SHA256"] == sha(resp.content)
    assert "fan-history-draft.moi" in resp.headers["Content-Disposition"]
    assert resp.headers["Cache-Control"] == "no-store"
    verify(before, resp.content, values)
    assert len(seen) == 16 and not peer.events and not service.plans
    assert peer.files == before and service.storage.load(options.capture_id) == original


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "what", ["cycle", "unstable", "odd", "elapsed", "mix", "binding", "backup"]
)
async def test_no_stale_or_unstable_export(native_link, what):
    peer, service, options, values, _ = await target_with_counter(native_link)
    advance(values)
    report = await totals.review(service, options)
    key = report["copy_binding_sha256"]
    data = options.model_dump()
    if what == "cycle":
        advance(values)
    elif what == "unstable":
        values[3, 33].append(1234)
    elif what == "odd":
        advance(values, 1)
    elif what == "elapsed":
        values[4, 33][0] += 1
    elif what == "mix":
        values[3, 15][0] += 2
    elif what == "binding":
        key = "0" * 64
    else:
        data["snapshot_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="backup|cycle changed"):
        await copies.export(service, copies.CopyRequest(**data, copy_binding_sha256=key))
    assert not peer.events and not service.plans


@pytest.mark.parametrize("value", [-1, 2**32, 1.2, True, None])
def test_require_native_unsigned(value):
    with pytest.raises(ValueError, match="Unsigned32"):
        copies.unsigned(value)


def test_round_trip_rejects_an_unrelated_change(monkeypatch):
    data = files()
    image, a, *_ = merged(data)
    reference = {
        "fan_command": {"changes": 12, "seconds": 470},
        "fan_status": {"changes": 14, "seconds": 466},
    }
    sample = {
        name: {"changes": v["changes"] + 2, "seconds": v["seconds"] + 20}
        for name, v in reference.items()
    }
    points = {"fan_command": "binary-output,813", "fan_status": "binary-input,812"}
    rows, status = totals.compare(points, reference, [sample, sample])
    assert status == "live_ahead"
    old = copies.rebuild

    def damaged(app, edits):
        data = old(app, edits)
        # A valid but unrelated device rename in the forward copy must also fail.
        if app.data == a.data:
            parsed = MoiIdentity(data)
            raw = bytearray(parsed.data)
            last = parsed.root["properties"][2390]["value_end_offset"] - 2
            raw[last] = ord("Z") if raw[last] != ord("Z") else ord("Y")
            assert MoiIdentity(bytes(raw)).summary()["name"] != a.summary()["name"]
            return bytes(raw)
        return data

    monkeypatch.setattr(copies, "rebuild", damaged)
    with pytest.raises(ValueError, match="unrelated native byte"):
        copies.carry(image, rows)


@pytest.mark.asyncio
async def test_equal_counters_do_not_create_an_export(native_link):
    peer, svc, opts, _, _ = await target_with_counter(native_link)
    report = await totals.review(svc, opts)
    assert "copy_binding_sha256" not in report
    with pytest.raises(ValueError, match="cycle changed"):
        await copies.export(
            svc, copies.CopyRequest(**opts.model_dump(), copy_binding_sha256="a" * 64)
        )
    assert not peer.events and not svc.plans


@pytest.mark.asyncio
async def test_replacing_the_archive_between_read_and_copy_rejects_export(native_link, monkeypatch):
    peer, svc, opts, values, _ = await target_with_counter(native_link)
    advance(values)
    proof = await totals.review(svc, opts)
    request = copies.CopyRequest(
        **opts.model_dump(), copy_binding_sha256=proof["copy_binding_sha256"]
    )
    real = svc.check_capture
    reads = []

    def check(q):
        capture, data = real(q)
        reads.append(1)
        if len(reads) == 3:
            return {**capture, "evidence_sha256": "a" * 64}, data
        return capture, data

    monkeypatch.setattr(svc, "check_capture", check)
    with pytest.raises(ValueError, match="backup changed during export"):
        await copies.export(svc, request)
    assert len(reads) == 3 and not peer.events and not svc.plans
