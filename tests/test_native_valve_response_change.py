"""An independently authored peer exercises retuning and restoration without removing the interlock."""

from copy import deepcopy

import pytest
from bms_tool import native_inline_draft as draft
from bms_tool import native_inline_grouped_valve as valve
from bms_tool import native_inline_valve_observation as running
from bms_tool import native_valve_response_change as change
from bms_tool.moi_identity import MoiIdentity, sha

from . import test_native_inline_grouped_readback as peer_reads
from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_grouped import FIRST, capture, joined, original
from .test_native_inline_grouped_valve import check_grouped_activation


@pytest.mark.parametrize("model", ["MS-VMA1630-0", "FX-PCV1630-0"])
@pytest.mark.parametrize("sampling", ["completed-second", "guarded-second", "alternating-pulses"])
def test_response_only_preserves_every_other_record(model, sampling):
    files = joined(model)
    old, new = [
        draft.compile_draft(
            files, None, FIRST, "control", "ordered-activities", sampling, early_taper=early
        )[0]
        for early in (False, True)
    ]
    live = {**files, 3: old}
    digest = sha(MoiIdentity(old).data)
    image, report = change.revise(live, digest, old, new)
    assert image == new
    assert len(report["changed_fields"]) == 7
    assert sum(x["property"] == 3113 for x in report["changed_fields"]) == 4
    assert report["identifier_counts"]["added"] == report["identifier_counts"]["removed"] == 0
    with pytest.raises(ValueError, match="installed drawing"):
        change.revise(files, digest, old, new)
    with pytest.raises(ValueError, match="standard to early"):
        change.delta(MoiIdentity(new), MoiIdentity(old))
    shadow = draft.compile_draft(files, None, FIRST, "observe", "ordered-activities", sampling)[0]
    with pytest.raises(ValueError, match="order or IDs"):
        change.delta(MoiIdentity(shadow), MoiIdentity(new))


def test_rejects_active_heat_high_air_or_unverified_state():
    cool = {"duct": 107, "limit": 125, "actual_valve": 0, "proposed_valve": 0}
    ok = {"status": "matched"}
    change.check_idle([cool], ok)
    for fault in ({"duct": 125}, {"actual_valve": 1}, {"proposed_valve": 1}):
        with pytest.raises(ValueError, match="zero heat"):
            change.check_idle([cool, {**cool, **fault}], ok)
    with pytest.raises(ValueError, match="zero heat"):
        change.check_idle([], ok)
    with pytest.raises(ValueError, match="zero heat"):
        change.check_idle([cool], {"status": "inconclusive"})


@pytest.mark.parametrize("routed", [False, True])
@pytest.mark.parametrize("low_gain", [False, True], ids=["early", "low-gain"])
async def test_response_change_verifies_idle_prior_command_and_restores_it(
    native_link, monkeypatch, routed, low_gain
):
    peer, _, _, service, target = native_link

    async def edit(tick, source, use, receipt, detail, previous):
        tick.permission_inputs = False
        current = await capture(service, target, "before-response-change")
        candidate, drawing = draft.from_captures(
            service,
            draft.RetainedDraft(
                **target,
                **source,
                operation_id="review-new-response",
                first_instance=FIRST,
                prototype_source="built-in",
                layout="ordered-activities",
                sampling="alternating-pulses",
                purpose="control",
                early_taper=not low_gain,
                low_gain=low_gain,
                include_identifier_counts=True,
            ),
        )
        reference = change.PreviousValve(
            receipt_id=receipt["intent"]["id"],
            last_restore_time=detail["last_restore_time"],
            native_sha256=receipt["intent"]["native_payload_sha256"],
        )
        options = use.model_copy(
            update={
                **current,
                "operation_id": "change-response-review",
                "control_draft_sha256": drawing["review_sha256"],
                "early_taper": not low_gain,
                "low_gain": low_gain,
                "previous_valve": reference,
            }
        )
        mark = len(peer.events)
        with pytest.raises(ValueError, match="standard valve"):
            await valve.review(
                service,
                options.model_copy(
                    update={
                        "previous_valve": reference.model_copy(update={"native_sha256": "0" * 64})
                    }
                ),
            )
        with pytest.raises(ValueError, match="zero heat"):
            await valve.review(service, options)
        with pytest.raises(ValueError, match="standard valve"):
            await valve.review(
                service, options.model_copy(update={"routed_valve_reads": not routed})
            )
        with pytest.raises(ValueError, match="proportional inline"):
            await valve.review(service, options.model_copy(update={"parallel_fan": True}))
        with pytest.raises(ValueError, match="proportional inline"):
            await valve.review(
                service, options.model_copy(update={"early_taper": False, "low_gain": False})
            )
        read = peer_reads.limits

        def idle(t):
            return {**read(t), "mean": 0.0, "duct": 70.0, "proposed_valve": 0.0, "permit": False}

        monkeypatch.setattr(peer_reads, "limits", idle)
        plan = await valve.review(service, options)
        assert plan["live_review"]["idle_reads"] >= 30
        for part in ("valve_request", "compilation", "live_review"):
            assert plan[part].get("routed_valve_reads", False) is routed
        assert not plan["compilation"]["connections"]
        assert not plan["compilation"]["added_objects"]
        assert plan["compilation"]["response_change"]["receipt_id"] == receipt["intent"]["id"]
        assert peer.files[3] == previous
        assert ("state", "start-restore") not in peer.events[mark:]
        req = valve.ValveApply(
            operation_id="apply-new-response",
            token=plan["token"],
            review_sha256=plan["review_sha256"],
            application_transfer_confirmed=True,
            valve_connection_confirmed=True,
        )
        with pytest.raises(ValueError, match="Confirm only"):
            await service.apply_reviewed(req, default_edit=False, inline_kind=valve.KIND)
        with pytest.raises(ValueError, match="already consumed"):
            await service.apply_reviewed(
                req.model_copy(update={"response_change_confirmed": True}),
                default_edit=False,
                inline_kind=valve.KIND,
            )
        fresh = await valve.review(service, options)
        assert fresh["token"] != plan["token"]
        req = req.model_copy(
            update={"token": fresh["token"], "review_sha256": fresh["review_sha256"]}
        )
        assert ("state", "start-restore") not in peer.events[mark:]
        peer.decode_image(candidate)
        changed = await service.apply_reviewed(
            req.model_copy(update={"response_change_confirmed": True}),
            default_edit=False,
            inline_kind=valve.KIND,
        )
        assert changed["result"]["status"] == "verified", changed["result"]
        intent = changed["intent"]
        assert intent["response_change_confirmed"]
        assert intent["valve_request"].get("low_gain", False) is low_gain
        assert ("low_gain" in intent["valve_request"]) is low_gain
        assert ("early_taper" in intent["valve_request"]) is not low_gain
        swapped = deepcopy(intent)
        swapped["valve_request"].update(early_taper=low_gain, low_gain=not low_gain)
        with pytest.raises(ValueError):
            valve.reconstruct(service, swapped)
        assert valve.reconstruct(service, intent) == peer.files[3] == candidate
        altered = deepcopy(intent)
        altered["response_change_confirmed"] = False
        with pytest.raises(ValueError, match="not confirmed"):
            valve.reconstruct(service, altered)
        altered = deepcopy(intent)
        altered["compilation"]["changed_fields"].pop()
        with pytest.raises(ValueError, match="confirmed receipt"):
            valve.reconstruct(service, altered)

        def taper(t):
            return {
                **read(t),
                "mean": 42.0,
                "demand": 100.0,
                "duct": 115.0,
                "proposed_valve": 8.0 if low_gain else 25.0,
                "permit": True,
            }

        monkeypatch.setattr(peer_reads, "limits", taper)
        observed = await running.observe(
            service,
            running.ValveObservation(
                **target, operation_id="read-changed-valve", receipt_id=intent["id"]
            ),
        )
        assert observed["comparison"]["status"] == "matched"
        assert observed["discharge_response"]["throttle_band_f"] == (125 if low_gain else 40)
        assert (
            observed["comparison"]["discharge_observation"]["status"]
            == "within-limit-while-sampled"
        )
        assert not observed["comparison"]["physical_position_verified"]
        with pytest.raises(ValueError, match="latest valve"):
            await valve.review(service, options)
        await original(service, peer, target, "prior-response", current, previous)
        assert peer.files[3] == previous

    await check_grouped_activation(
        native_link, monkeypatch, "alternating-pulses", routed=routed, after_connection=edit
    )
