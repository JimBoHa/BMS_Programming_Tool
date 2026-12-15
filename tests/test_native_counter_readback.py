"""Check three distinct elapsed-time sources using real routed service code on a local peer."""

import copy
import struct
from types import MethodType

import pytest
from bacpypes3.apdu import ReadPropertyACK
from bacpypes3.constructeddata import Any
from bacpypes3.primitivedata import (
    Boolean,
    CharacterString,
    Enumerated,
    ObjectIdentifier,
    Real,
    Unsigned,
)

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_monitor import observation_peer
from .test_native_snapshot_restore import (
    apply_request,
    consume_historical_storage,
    mutations,
    real_slot,
    saved_request,
    with_counter,
)


@pytest.mark.parametrize(
    "case,expected",
    [
        ("match", "live_matches_application"),
        ("other", "live_differs_from_both"),
        ("zero", "live_matches_storage"),
        ("changed", "unconfirmed"),
        ("bad-type", "unconfirmed"),
        ("renamed", "unconfirmed"),
        ("unreliable", "unconfirmed"),
        ("out-of-service", "unconfirmed"),
        ("device-change", "unconfirmed"),
        ("missing-property", "unconfirmed"),
    ],
)
async def test_elapsed_disagreement_never_releases_receipt(native_link, case, expected):
    peer, _, _, native, target = native_link
    historical = with_counter(object_type=5, pid=33, label="Timer input")
    peer.files = copy.deepcopy(historical)
    cap = await native.capture(**target, operation_id="capture-runtime-counter")
    old, _ = native.storage.load(cap["id"])
    real_slot(peer.files, 4, struct.pack(">f", 22.5))
    consume_historical_storage(peer, historical)
    reads = elapsed_peer(peer, case)
    plan = await native.preview_snapshot_restore(
        **target, **saved_request(old), operation_id="review-runtime-counter"
    )
    answer = await native.apply_snapshot_restore(**apply_request(plan))
    await check_elapsed(native, peer, answer, case, expected, reads)


def elapsed_peer(peer, case):
    before = peer.do_ReinitializeDeviceRequest

    async def state(self, request):
        await before(request)
        if str(request.reinitializedStateOfDevice) == "end-restore":
            real_slot(self.files, -5, bytes(4))

    peer.do_ReinitializeDeviceRequest = MethodType(state, peer)
    reads = []
    default = peer.do_ReadPropertyRequest

    async def counter(self, req):
        if tuple(map(int, req.objectIdentifier)) != (5, 77):
            return await default(req)
        pid = int(req.propertyIdentifier)
        reads.append(pid)
        if case == "device-change" and reads.count(33) == 2:
            self.metadata["object-name"] = "Replacement"
        if case == "missing-property" and pid == 33:
            return await default(req)
        value = {"other": 6, "zero": 0, "changed": 7 + reads.count(33)}.get(case, 7)
        atom = {
            75: ObjectIdentifier((5, 77)),
            77: CharacterString("Other" if case == "renamed" else "Timer input"),
            81: Boolean(case == "out-of-service"),
            103: Enumerated(3 if case == "unreliable" else 0),
            33: Real(7) if case == "bad-type" else Unsigned(value),
        }[pid]
        await self.response(
            ReadPropertyACK(
                context=req,
                objectIdentifier=req.objectIdentifier,
                propertyIdentifier=req.propertyIdentifier,
                propertyValue=Any(atom),
            )
        )

    peer.do_ReadPropertyRequest = MethodType(counter, peer)
    return reads


async def check_elapsed(native, peer, answer, case, expected, reads):
    outcome = answer["result"]
    assert answer["pending"] and outcome["status"] == "unknown", outcome
    assert "advancing runtime counters" in outcome["error"]
    evidence = outcome["counter_readback"]
    assert evidence["object"] == "binary-value,77" and evidence["property"] == 33
    assert evidence["writes"] == 0 and not evidence["saved_counter_verified"]
    assert evidence["status"] == expected, evidence
    assert evidence["application_seconds"] == 7 and evidence["saved_seconds"] == 0
    if expected == "unconfirmed":
        assert "live_seconds" not in evidence and evidence["error"]
    else:
        assert reads.count(33) == 2 and evidence["live_seconds"] == {"other": 6, "zero": 0}.get(
            case, 7
        )
    assert mutations(peer).count(("state", "start-restore")) == 1
    if case == "match":
        real_slot(peer.files, -5, (7).to_bytes(4, "big"))
        retry = await native.reconcile(
            operation_id="counter-storage-refreshed", receipt_id=answer["intent"]["id"]
        )
        assert not retry["pending"] and retry["latest_readback"]["status"] == "verified"
        assert retry["result"] == outcome
        assert mutations(peer).count(("state", "start-restore")) == 1


async def test_clock_can_advance_with_unresolved_elapsed_storage(native_link):
    from bms_tool.native_inline_monitor_transfer import MonitorApply, MonitorReview, review

    peer, _, _, service, target = native_link
    observation_peer(peer, "", firmware="6.2.2.6")
    peer.files = with_counter(object_type=5, pid=33, label="Timer input", base=peer.files)
    reads = elapsed_peer(peer, "match")
    cap = await service.capture(**target, operation_id="original-clock-source")
    plan = await review(
        service,
        MonitorReview(
            **target,
            operation_id="review-counter-witness",
            capture_id=cap["id"],
            snapshot_sha256=cap["snapshot_evidence_sha256"],
            first_instance=100,
        ),
    )
    answer = await service.apply_reviewed(
        MonitorApply(
            operation_id="apply-counter-witness",
            token=plan["token"],
            review_sha256=plan["review_sha256"],
            monitor_confirmed=True,
            application_transfer_confirmed=True,
        ),
        default_edit=False,
        inline_kind="inline-monitor",
    )
    await check_elapsed(service, peer, answer, "match", "live_matches_application", reads)
    assert answer["result"]["diagnostic_execution"]["status"] == "advancing"
