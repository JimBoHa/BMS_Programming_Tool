"""Recover the original from a running diagnostic, with real UDP or an explicit refusal."""

import pytest
from bms_tool.moi_identity import MoiIdentity
from bms_tool.moi_parameters import ParameterApplication
from bms_tool.native_inline_monitor_transfer import ClockMonitorReview, MonitorApply, review
from bms_tool.native_monitor_return import (
    EVENT,
    ReturnApply,
    ReturnReview,
    apply_return,
    review_return,
)

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_counter_readback import elapsed_peer
from .test_native_inline_handoff import OPTIONS, peer_sources
from .test_native_snapshot_restore import mutations, real_slot, with_counter


async def pending_clock(link, *, model="FX-PCV1630-0"):
    peer, _, _, native, target = link
    peer_sources(peer, model=model)
    peer.files = with_counter(object_type=5, pid=33, label="Timer input", base=peer.files)
    elapsed_peer(peer, "match")
    original = ParameterApplication(peer.files[3], peer.files[11], peer.files[12]).compile()[0]
    cap = await native.capture(**target, operation_id="clock-ground-truth")
    preview = await review(
        native,
        ClockMonitorReview(
            **target,
            **OPTIONS,
            operation_id="review-instrumentation",
            first_instance=100,
            capture_id=cap["id"],
            snapshot_sha256=cap["snapshot_evidence_sha256"],
        ),
    )
    result = await native.apply_reviewed(
        MonitorApply(
            operation_id="install-instrumentation",
            token=preview["token"],
            review_sha256=preview["review_sha256"],
            monitor_confirmed=True,
            application_transfer_confirmed=True,
        ),
        default_edit=False,
        inline_kind="inline-monitor",
    )
    assert (
        result["pending"]
        and result["result"]["counter_readback"]["status"] == "live_matches_application"
    )
    assert (
        result["result"]["diagnostic_execution"]["network_inputs"]["status"]
        == "owner-check-required"
    )
    options = ReturnReview(
        **target, receipt_id=result["intent"]["id"], operation_id="review-clock-return"
    )
    with pytest.raises(ValueError, match="Read back"):
        await review_return(native, options)
    peer.owners_present = True
    data = await native.reconcile(receipt_id=options.receipt_id, operation_id="clock-check-storage")
    assert (
        data["pending"]
        and data["latest_readback"]["diagnostic_execution"]["network_inputs"]["status"] == "present"
    )
    return options, data, original


def approval(review):
    return ReturnApply(
        operation_id="one-original-return",
        token=review["token"],
        review_sha256=review["review_sha256"],
        original_return_confirmed=True,
        application_transfer_confirmed=True,
        unresolved_counter_confirmed=True,
    )


async def test_one_return_and_original_receipt_survive_counter_delay(native_link):
    peer, _, _, native, _ = native_link
    options, old, original = await pending_clock(native_link)
    applied = peer.files[3]
    plan = await review_return(native, options)
    assert plan["original_capture_id"] == old["intent"]["backup_id"]
    assert plan["live_counter"]["live_seconds"] == 7
    assert plan["live_counter"]["saved_seconds"] == 0
    request = approval(plan)
    answer = await apply_return(native, request)
    assert answer["intent"] == old["intent"] and answer["result"] == old["result"]
    assert (
        applied != peer.files[3] and MoiIdentity(original).data == MoiIdentity(peer.files[3]).data
    )
    assert answer["pending"] and answer["latest_readback"]["status"] == "unknown"
    assert answer["latest_readback"]["returned_image"]["saved_counter_verified"] is False
    assert answer["latest_readback"]["counter_readback"]["status"] == "live_matches_application"
    assert sum(e["stage"] == EVENT for e in answer["events"]) == 1
    with pytest.raises(ValueError, match="unused"):
        await apply_return(native, request)
    with pytest.raises(ValueError, match="Read back"):
        await review_return(native, options)
    real_slot(peer.files, -5, (7).to_bytes(4, "big"))
    check = await native.reconcile(
        receipt_id=options.receipt_id, operation_id="original-storage-settled"
    )
    assert not check["pending"] and check["latest_readback"]["status"] == "recovered_original"
    assert check["result"] == old["result"]
    assert mutations(peer).count(("state", "start-restore")) == 2


@pytest.mark.parametrize(
    "fault",
    [
        "other-target",
        "changed-file",
        "new-command",
        "new-event",
        "expired",
        "no-confirmation",
        "new-reading",
    ],
)
async def test_refusal_never_sends_a_second_program(native_link, fault):
    peer, _, _, native, _ = native_link
    options, _, _ = await pending_clock(native_link)
    before = peer.files[3]
    if fault == "other-target":
        with pytest.raises(ValueError, match="Read back"):
            await review_return(native, options.model_copy(update={"device": "device,99"}))
    else:
        plan = await review_return(native, options)
        request = approval(plan)
        if fault == "changed-file":
            real_slot(peer.files, -5, (1).to_bytes(4, "big"))
        elif fault == "new-command":
            peer.extra_command = True
        elif fault == "new-event":
            native.storage.event(options.receipt_id, "new-observation", {})
        elif fault == "expired":
            native.plans[request.token]["expires"] = 0
        elif fault == "no-confirmation":
            request = request.model_copy(update={"unresolved_counter_confirmed": False})
        elif fault == "new-reading":
            elapsed_peer(peer, "other")
        with pytest.raises(
            ValueError, match="changed|expired|Read back|Confirm|active|owners|Auto|SYSTEM-MODE"
        ):
            await apply_return(native, request)
        with pytest.raises(ValueError, match="unused"):
            await apply_return(native, approval(plan))
    assert native.storage.receipt(options.receipt_id)["pending"]
    assert mutations(peer).count(("state", "start-restore")) == 1
    assert peer.files[3] == before


async def test_lost_ack_has_one_durable_attempt_and_no_retry(native_link):
    peer, _, _, native, _ = native_link
    options, old, _ = await pending_clock(native_link)
    plan = await review_return(native, options)
    peer.mode = "drop-end"
    result = await apply_return(native, approval(plan))
    assert result["pending"] and result["result"] == old["result"]
    assert result["events"][-1]["stage"] == "return-incomplete"
    with pytest.raises(ValueError, match="Read back"):
        await review_return(native, options)
    result = await native.reconcile(
        receipt_id=options.receipt_id, operation_id="recover-lost-response"
    )
    assert (
        result["pending"]
        and result["latest_readback"]["returned_image"]["saved_counter_verified"] is False
    )
    assert mutations(peer).count(("state", "start-restore")) == 2
