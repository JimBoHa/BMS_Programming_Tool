"""Exercise recovery with independent authored controller state and UDP transfers."""

import pytest
from bms_tool import native_failed_start_return as restore
from bms_tool.moi_identity import MoiIdentity, sha

from .test_native_application_start_failure import failed_station
from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_default_transfer import mutations
from .test_native_order_recovery_transfer import selected_target


async def prepare(link, target):
    peer, _, _, native, _ = link
    parent, original, candidate, _ = await failed_station(link, "complete", target)
    result = await native.reconcile(receipt_id=parent["id"], operation_id="inspect-failed-start")
    details = result["latest_readback"]["application_start"]
    assert details["status"] == "image_present_application_not_running"
    assert details["image_sha256"] == sha(candidate)
    options = restore.Review(**target, receipt_id=parent["id"], operation_id="review-failed-start")
    image, _ = native.restore_source(
        {
            "restore_capture_id": original["id"],
            "restore_snapshot_sha256": original["evidence_sha256"],
        }
    )
    prior = peer.do_ReinitializeDeviceRequest

    async def start_original(req):
        await prior(req)
        if str(req.reinitializedStateOfDevice) == "end-restore" and peer.files[3] == image:
            peer.metadata["system-status"] = 0
            peer.metadata["application-software-version"] = original["identity"][
                "application-software-version"
            ]

    peer.do_ReinitializeDeviceRequest = start_original
    return options, result, image


def action(plan):
    return restore.Apply(
        token=plan["token"],
        review_sha256=plan["review_sha256"],
        operation_id="recover-failed-image",
        application_transfer_confirmed=True,
        original_return_confirmed=True,
    )


@pytest.mark.parametrize("routed", [False, True])
async def test_only_acknowledged_nonstarting_image_returns_once(native_link, routed):
    peer, _, _, native, _ = native_link
    async with selected_target(native_link, routed) as target:
        options, first, image = await prepare(native_link, target)
        before = list(mutations(peer))
        plan = await restore.review(native, options)
        assert plan["payload_sha256"] == sha(image)
        assert plan["native_payload_sha256"] == sha(MoiIdentity(image).data)
        assert plan["failed_start"] == first["latest_readback"]["application_start"]
        assert mutations(peer) == before
        result = await restore.apply(native, action(plan))
        assert not result["pending"], result["events"][-1]
        assert result["result"] == first["result"]
        current = result["latest_readback"]
        assert current["status"] == "recovered_original"
        assert current["operational"] and not current["proposed_change_verified"]
        assert peer.files[3] == image
        assert current["native_sha256"] == plan["native_payload_sha256"]
        assert mutations(peer).count(("state", "start-restore")) == 1
        assert mutations(peer).count(("state", "end-restore")) == 1
        with pytest.raises(ValueError):
            await restore.apply(native, action(plan))
        with pytest.raises(ValueError):
            await restore.review(native, options)


@pytest.mark.parametrize("change", ["prefix", "version", "online", "id", "review", "readback"])
async def test_changed_recovery_evidence_prevents_restore(native_link, change):
    peer, _, _, native, target = native_link
    options, prior, _ = await prepare(native_link, target)
    plan = await restore.review(native, options)
    before = list(mutations(peer))
    if change == "prefix":
        image = peer.files[3]
        peer.files[3] = bytes([image[0] ^ 1]) + image[1:]
    elif change == "version":
        peer.metadata["firmware-revision"] = "replacement"
    elif change == "online":
        peer.metadata["system-status"] = 0
    elif change == "id":
        peer.instance = 2
    elif change == "review":
        native.plans[plan["token"]]["expires"] = 0
    else:
        native.storage.event(options.receipt_id, "readback", {"status": "unknown"})
    with pytest.raises(ValueError):
        await restore.apply(native, action(plan))
    assert mutations(peer) == before and native.storage.receipt(options.receipt_id)["pending"]
    assert native.storage.receipt(options.receipt_id)["result"] == prior["result"]


async def test_unknown_return_never_replays(native_link):
    peer, _, _, native, target = native_link
    options, _, _ = await prepare(native_link, target)
    plan = await restore.review(native, options)
    peer.mode = "drop-block"
    result = await restore.apply(native, action(plan))
    assert result["pending"] and result["events"][-1]["stage"] == "failed-start-return-incomplete"
    with pytest.raises(ValueError):
        await restore.review(native, options)
    assert mutations(peer).count(("state", "start-restore")) == 1
    assert ("state", "end-restore") not in mutations(peer)


@pytest.mark.parametrize("scenario", ["recover", "bad-byte", "running", "receipt-change"])
async def test_interrupted_monitor_returns_original_only(native_link, scenario):
    from bacpypes3.apdu import ReadPropertyACK
    from bacpypes3.constructeddata import Any
    from bacpypes3.primitivedata import Unsigned
    from bms_tool.native_inline_monitor_transfer import MonitorApply, MonitorReview, review

    from .test_native_inline_monitor import observation_peer

    peer, _, _, native, target = native_link
    observation_peer(peer, "")
    cap = await native.capture(**target, operation_id="capture-initial")
    plan = await review(
        native,
        MonitorReview(
            **target,
            operation_id="review-sampling",
            capture_id=cap["id"],
            snapshot_sha256=cap["snapshot_evidence_sha256"],
            first_instance=100,
        ),
    )
    write = peer.do_AtomicWriteFileRequest

    async def lost_second(req):
        if req.accessMethod.streamAccess.fileStartPosition:
            return
        await write(req)

    peer.do_AtomicWriteFileRequest = lost_second
    initial = await native.apply_reviewed(
        MonitorApply(
            operation_id="trial-clock",
            token=plan["token"],
            review_sha256=plan["review_sha256"],
            monitor_confirmed=True,
            application_transfer_confirmed=True,
        ),
        default_edit=False,
        inline_kind="inline-monitor",
    )
    assert initial["pending"] and initial["events"][-1]["stage"] == "dispatch-application-block"
    peer.files[3] = bytes(peer.stage)
    assert peer.files[3]
    peer.restore = False
    peer.do_AtomicWriteFileRequest = write
    peer.metadata["system-status"] = 2
    read = peer.do_ReadPropertyRequest
    restart = peer.do_ReinitializeDeviceRequest

    async def state(req):
        if str(req.reinitializedStateOfDevice) == "end-restore":
            peer.metadata["system-status"] = 0
        await restart(req)

    async def read_size(req):
        if str(req.propertyIdentifier) == "file-size":
            return await peer.response(
                ReadPropertyACK(
                    context=req,
                    objectIdentifier=req.objectIdentifier,
                    propertyIdentifier=req.propertyIdentifier,
                    propertyValue=Any(Unsigned(len(peer.files[3]))),
                )
            )
        await read(req)

    peer.do_ReinitializeDeviceRequest = state
    peer.do_ReadPropertyRequest = read_size
    options = restore.Review(
        **target, operation_id="review-return", receipt_id=initial["intent"]["id"]
    )
    before = list(mutations(peer))
    recovery = await restore.review(native, options)
    assert recovery["failed_start"]["status"] == "interrupted_inline_prefix"
    assert recovery["failed_start"]["prefix_sha256"] == sha(peer.files[3])
    assert recovery["payload_sha256"] != initial["intent"]["payload_sha256"]
    if scenario == "recover":
        returned = await restore.apply(native, action(recovery))
        assert not returned["pending"], returned["events"][-1]
        assert returned["latest_readback"]["status"] == "recovered_original"
        assert returned["result"] == initial["result"]
        assert sha(peer.files[3]) == recovery["payload_sha256"]
        assert mutations(peer).count(("state", "start-restore")) == 2
        assert mutations(peer).count(("state", "end-restore")) == 1
        return
    if scenario == "bad-byte":
        data = peer.files[3]
        peer.files[3] = data[:-1] + bytes([data[-1] ^ 1])
    elif scenario == "running":
        peer.metadata["system-status"] = 0
    else:
        native.storage.event(options.receipt_id, "readback", {"status": "unknown"})
    with pytest.raises(ValueError):
        await restore.apply(native, action(recovery))
    assert mutations(peer) == before and native.storage.receipt(options.receipt_id)["pending"]


async def shorter_trial(link, target, monkeypatch, interrupted):
    """Use two authored images on one peer. Only the trial compiler is a test double."""
    from types import SimpleNamespace

    from bacpypes3.apdu import ReadPropertyACK
    from bacpypes3.basetypes import DateTime, TimeStamp
    from bacpypes3.constructeddata import Any
    from bacpypes3.primitivedata import Date, ObjectIdentifier, Time, Unsigned
    from bms_tool.application_store import private_write
    from bms_tool.native_applications import INLINE_OPERATIONS

    from .test_native_inline_monitor import observation_peer
    from .test_native_inline_sequence import authored_source

    peer, _, _, native, _ = link
    observation_peer(peer, "")
    peer.files = authored_source(catalog=True)
    cap = await native.capture(**target, operation_id="capture-longer-original")
    original, _ = native.restore_source(
        {
            "restore_capture_id": cap["id"],
            "restore_snapshot_sha256": cap["snapshot_evidence_sha256"],
        }
    )
    candidate = authored_source()[3]
    assert len(original) > len(candidate) > 128
    kind = "authored-short-trial"

    def reconstruct(service, intent):
        assert service is native and intent["payload_sha256"] == sha(candidate)
        return candidate

    task = SimpleNamespace(PROFILE=kind, CONFIRMATION="test_confirmed", reconstruct=reconstruct)
    monkeypatch.setitem(INLINE_OPERATIONS, kind, task)
    parent = native.storage.intent(
        {
            "id": "a" * 32,
            "target": cap["target"],
            "identity": cap["identity"],
            "old_name": cap["identity"]["object-name"],
            "new_name": cap["identity"]["object-name"],
            "old_instance": peer.instance,
            "new_instance": peer.instance,
            "connector_config": native.bacnet.config,
            "change_kind": kind,
            "operation_profile": kind,
            "test_confirmed": True,
            "application_transfer_confirmed": True,
            "backup_id": cap["id"],
            "payload_sha256": sha(candidate),
            "native_payload_sha256": sha(MoiIdentity(candidate).data),
        }
    )
    rid = parent["id"]
    if interrupted:
        private_write(
            native.storage.capture_folder(cap["id"]) / "reviewed-application.bin", candidate
        )
        for stage in (
            "dispatch-start-restore",
            "ack-start-restore",
            "restore-preparation-start",
            "restore-preparation-finished",
        ):
            native.storage.event(rid, stage, {})
        for at in (0, 64):
            native.storage.event(
                rid,
                "dispatch-application-block",
                dict(
                    file=3,
                    service=7,
                    offset=at,
                    bytes=64,
                    payload_sha256=sha(candidate[at : at + 64]),
                ),
            )
        peer.files[3] = candidate[:64]
    else:
        native.storage.event(
            rid,
            "application-file-acknowledged",
            {"file": 3, "bytes": len(candidate), "sha256": sha(candidate)},
        )
        native.storage.event(rid, "ack-end-restore", {})
        peer.files[3] = candidate
        peer.instance = 1
        peer.metadata.update({"object-name": "No Application", "application-software-version": ""})
    native.storage.finish(
        rid,
        {
            "status": "unknown",
            "may_have_applied": True,
            "protocol_accepted": not interrupted,
            "intent_sha256": parent["evidence_sha256"],
        },
    )
    peer.metadata["system-status"] = 2
    previous = peer.do_ReadPropertyRequest
    restart = peer.do_ReinitializeDeviceRequest
    reads = []

    async def read(req):
        prop = str(req.propertyIdentifier)
        if req.objectIdentifier == ObjectIdentifier((10, 3)) and prop == "file-size":
            value = Unsigned(len(peer.files[3]))
        elif prop == "last-restore-time":
            value = TimeStamp(dateTime=DateTime(date=Date("2020-01-03"), time=Time("04:05:06")))
        else:
            if prop == "3380":
                reads.append(peer.application_capacity)
                if getattr(peer, "replace_during_capacity", False):
                    peer.metadata["firmware-revision"] = "replacement"
                if getattr(peer, "unavailable_capacity", False):
                    from bacpypes3.errors import ExecutionError

                    raise ExecutionError(errorClass="property", errorCode="unknown-property")
            return await previous(req)
        return await peer.response(
            ReadPropertyACK(
                context=req,
                objectIdentifier=req.objectIdentifier,
                propertyIdentifier=req.propertyIdentifier,
                propertyValue=Any(value),
            )
        )

    async def activate(req):
        await restart(req)
        if str(req.reinitializedStateOfDevice) == "end-restore" and peer.files[3] == original:
            peer.metadata["system-status"] = 0
            peer.metadata["application-software-version"] = cap["identity"][
                "application-software-version"
            ]

    peer.do_ReadPropertyRequest = read
    peer.do_ReinitializeDeviceRequest = activate
    if not interrupted:
        observed = await native.reconcile(receipt_id=rid, operation_id="acknowledged-shorter")
        assert observed["latest_readback"]["application_start"]["compared_bytes"] == len(candidate)
    options = restore.Review(**target, receipt_id=rid, operation_id="review-longer-original")
    return options, original, len(candidate), reads


@pytest.mark.parametrize("interrupted", [True, False])
@pytest.mark.parametrize(
    "case", ["fits", "too-small", "changed", "lost-space", "different-station", "unknown"]
)
async def test_longer_original_needs_confirmed_capacity(
    native_link, monkeypatch, interrupted, case
):
    peer, _, _, native, _ = native_link
    async with selected_target(native_link, interrupted) as target:
        opts, original, trial_size, reads = await shorter_trial(
            native_link, target, monkeypatch, interrupted
        )
        before = list(mutations(peer))
        peer.application_capacity = len(original)
        if case == "too-small":
            peer.application_capacity -= 1
            with pytest.raises(ValueError, match="capacity"):
                await restore.review(native, opts)
            assert reads == [len(original) - 1]
        else:
            plan = await restore.review(native, opts)
            assert plan["capacity_check"] == {
                "prior_bound": trial_size,
                "reported_bytes": len(original),
            }
            assert plan["minimum_capacity"] == len(original)
            assert reads == [len(original)] and list(mutations(peer)) == before
            if case == "fits":
                recovered = await restore.apply(native, action(plan))
                assert reads == [len(original)] * 2
                assert not recovered["pending"] and peer.files[3] == original
                assert recovered["latest_readback"]["status"] == "recovered_original"
                assert mutations(peer).count(("state", "start-restore")) == 1
                return
            if case in ("changed", "lost-space"):
                peer.application_capacity += 1 if case == "changed" else -1
            peer.replace_during_capacity = case == "different-station"
            peer.unavailable_capacity = case == "unknown"
            error = {
                "changed": "changed after the review",
                "lost-space": "capacity",
                "different-station": "identity changed",
                "unknown": "unknown-property",
            }[case]
            with pytest.raises(ValueError, match=error):
                await restore.apply(native, action(plan))
            assert reads == [len(original), peer.application_capacity]
        assert list(mutations(peer)) == before
        assert native.storage.receipt(opts.receipt_id)["pending"]
