"""Keep both sampling trials, grouped observation, and valve activation separate."""

import pytest
from bms_tool import native_inline_draft as draft
from bms_tool import native_inline_grouped_valve as valve
from bms_tool import native_inline_valve_observation as running
from bms_tool import native_snapshot_restore as restore
from bms_tool.moi_identity import MoiIdentity, seal

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_grouped import FIRST, capture, installed, joined, original
from .test_native_inline_grouped_readback import check_receipt


def drafts(files):
    return [
        draft.compile_draft(files, None, FIRST, purpose, "ordered-activities", "completed-second")
        for purpose in ("observe", "control")
    ]


@pytest.mark.parametrize("model", ["FX-PCV1630-0", "MS-VMA1630-0"])
def test_configure_only_the_reviewed_destinations(model):
    files = joined(model)
    (obs, _), (active, review) = drafts(files)
    current = {**files, 3: obs}
    code, report = valve.connect(current, obs, active, review["compilation"])
    assert report["controls_outputs"] and not report["field_execution_verified"]
    assert len(report["added_objects"]) == 1 and len(report["connections"]) == 2
    assert MoiIdentity(code).data == MoiIdentity(active).data
    with pytest.raises(ValueError, match="differs"):
        valve.connect(files, obs, active, review["compilation"])
    with pytest.raises(ValueError, match="record delta"):
        valve.connect(current, obs, obs, review["compilation"])
    graph = review["compilation"]
    graph["control_edges"][0]["before"] = [0, 0, 0, 0]
    with pytest.raises(ValueError, match="destinations"):
        valve.connect(current, obs, active, graph)


async def test_grouped_activation_requires_receipt_and_recent_healthy_proof(
    native_link, monkeypatch
):
    await check_grouped_activation(native_link, monkeypatch, "completed-second")


async def test_guarded_valve_requires_the_same_sampling_method(native_link, monkeypatch):
    await check_grouped_activation(native_link, monkeypatch, "guarded-second")


async def test_alternating_pulses_observation_activation_and_recovery(native_link, monkeypatch):
    await check_grouped_activation(native_link, monkeypatch, "alternating-pulses")


async def test_early_taper_observation_activation_and_recovery(native_link, monkeypatch):
    await check_grouped_activation(native_link, monkeypatch, "alternating-pulses", early_taper=True)


async def test_low_gain_observation_activation_and_recovery(native_link, monkeypatch):
    await check_grouped_activation(native_link, monkeypatch, "alternating-pulses", low_gain=True)


async def test_routed_valve_review_apply_and_recovery(native_link, monkeypatch):
    await check_grouped_activation(native_link, monkeypatch, "alternating-pulses", routed=True)


@pytest.mark.asyncio
async def test_running_connection_compares_deliberately_adjusted_settings(native_link, monkeypatch):
    from . import test_native_inline_grouped_readback as peer_reads

    peer, _, _, service, target = native_link

    async def adjusted(tick, source, use, receipt, detail, expected):
        assert tick.permission_inputs
        assert "expected_settings" not in detail["comparison"]
        initial = peer_reads.limits

        def tuned(phase):
            row = initial(phase)
            # Keep the same headroom and active airflow decisions.
            return {**row, "threshold": 40.0, "limit": 122.0, "duct": row["duct"] - 3.0}

        with monkeypatch.context() as patch:
            patch.setattr(peer_reads, "limits", tuned)
            mark = len(peer.events)
            request = running.ValveObservation(
                **target,
                operation_id="compare-adjusted-control",
                receipt_id=receipt["intent"]["id"],
                include_permission_inputs=True,
                expected_settings={"lockout_cfm": 40, "max_da_t_f": 122},
            )
            report = await running.observe(service, request)
            assert report["read_only"] and not report["authorizes_transfer"]
            assert report["comparison"]["status"] == "matched"
            assert (
                report["comparison"]["expected_settings"] == request.expected_settings.model_dump()
            )
            assert all(row["limit"] == 122 and row["threshold"] == 40 for row in report["control"])
            assert report["evidence_sha256"] == seal(
                {k: v for k, v in report.items() if k != "evidence_sha256"}
            )
            assert not any(event[0] == "state" for event in peer.events[mark:])
            assert receipt == service.storage.receipt(receipt["intent"]["id"])
            assert peer.files[3] == expected

    await check_grouped_activation(
        native_link, monkeypatch, "alternating-pulses", after_connection=adjusted
    )


async def check_grouped_activation(
    native_link,
    monkeypatch,
    sampling,
    *,
    early_taper=False,
    low_gain=False,
    routed=False,
    after_connection=None,
):
    peer, _, _, service, target = native_link
    result, source, baseline = await installed(
        native_link, monkeypatch, sampling=sampling, early_taper=early_taper, low_gain=low_gain
    )
    peer.grouped_settings = {
        x["object"]: name for name, x in result["intent"]["compilation"]["new_avs"].items()
    }
    assert set(peer.grouped_settings.values()) == {"VLV-LOCKOUT-CFM", "MAX-DA-T"}
    expected, review = draft.from_captures(
        service,
        draft.RetainedDraft(
            **target,
            **source,
            operation_id="control-local-program",
            early_taper=early_taper,
            low_gain=low_gain,
            first_instance=FIRST,
            prototype_source="built-in",
            layout="ordered-activities",
            sampling=sampling,
            purpose="control",
            include_identifier_counts=True,
        ),
    )
    old = peer.files.copy()
    source2 = await capture(service, target, "pre-valve")
    options = valve.ValveReview(
        **target,
        **source2,
        operation_id="valve-test-review",
        early_taper=early_taper,
        low_gain=low_gain,
        routed_valve_reads=routed,
        observation_receipt_id=result["intent"]["id"],
        observation_sha256="0" * 64,
        control_draft_sha256=review["review_sha256"],
    )
    with pytest.raises(ValueError, match="latest"):
        await valve.review(service, options)

    async def activate(proof, tick):
        mark = len(peer.events)
        peer.budget[1292] = len(MoiIdentity(old[3]).records) + 31
        with pytest.raises(ValueError, match="latest matching"):
            await valve.review(service, options)
        use = options.model_copy(update={"observation_sha256": proof["evidence_sha256"]})
        if early_taper or low_gain:
            with pytest.raises(ValueError, match="discharge response"):
                await valve.review(
                    service, use.model_copy(update={"early_taper": False, "low_gain": False})
                )
        tick.restarted = True
        with pytest.raises(ValueError, match="restarted"):
            await valve.review(service, use)
        tick.restarted = False
        peer.changed_priority = True
        with pytest.raises(ValueError, match="clear active network input commands"):
            await valve.review(service, use)
        peer.changed_priority = False
        plan = await valve.review(service, use)
        for part in ("compilation", "live_review", "valve_request"):
            if routed:
                assert plan[part]["routed_valve_reads"] is True
            else:
                assert "routed_valve_reads" not in plan[part]
        if routed:
            assert 0 < plan["live_review"]["longest_poll_seconds"] <= 5
        assert (
            plan["compilation"]["controls_outputs"] and plan["live_review"]["confirmed_absent"] == 1
        )
        assert ("state", "start-restore") not in peer.events[mark:] and old == peer.files
        peer.decode_image(expected)
        req = valve.ValveApply(
            operation_id="apply-valve-test",
            token=plan["token"],
            review_sha256=plan["review_sha256"],
            application_transfer_confirmed=True,
            valve_connection_confirmed=True,
        )
        receipt = await service.apply_reviewed(req, default_edit=False, inline_kind=valve.KIND)
        assert not receipt["pending"] and receipt["result"]["status"] == "verified", receipt[
            "result"
        ]
        assert receipt["result"]["preservation"]["controls_outputs"]
        assert receipt["intent"]["valve_request"] == plan["valve_request"]
        assert not receipt["result"]["preservation"]["runtime_valve_response_verified"]
        assert MoiIdentity(peer.files[3]).data == MoiIdentity(expected).data
        assert valve.reconstruct(service, receipt["intent"]) == peer.files[3]
        with pytest.raises(ValueError, match="confirmed receipt"):
            valve.reconstruct(service, {**receipt["intent"], "payload_sha256": "0" * 64})
        with pytest.raises(ValueError, match="latest grouped"):
            valve.binding(service, use, result["intent"]["identity"])
        if sampling == "alternating-pulses":
            mark = len(peer.events)
            tick.connected_valve = True
            request = running.ValveObservation(
                **target, operation_id="live-valve-command", receipt_id=receipt["intent"]["id"]
            )
            with pytest.raises(ValueError, match="connection receipt"):
                running.reviewed(
                    service, request.model_copy(update={"receipt_id": result["intent"]["id"]})
                )
            if routed:
                duct = receipt["intent"]["compilation"]["points"]["duct"]
                previous = peer.do_ReadPropertyRequest
                attempts = []
                block = True

                async def lose_units(packet):
                    if (
                        str(packet.objectIdentifier) == duct
                        and int(packet.propertyIdentifier) == 117
                    ):
                        attempts.append(packet.apduInvokeID)
                        if block or len(attempts) in (1, 3):
                            return
                    await previous(packet)

                with monkeypatch.context() as isolated:
                    isolated.setattr(peer, "do_ReadPropertyRequest", lose_units)
                    with pytest.raises(ValueError, match="No reply during .*opening station check"):
                        await running.observe(
                            service, request.model_copy(update={"operation_id": "no-duct-units"})
                        )
                    assert len(attempts) == len(set(attempts)) == 3
                    attempts.clear()
                    block = False
                    recorded = await running.observe(service, request)
                assert (
                    len(attempts) == 4 and attempts[0] != attempts[1] and attempts[2] != attempts[3]
                )
                losses = recorded["missed_identity_reads"]
                assert 2 <= len(losses) <= 4
                assert [
                    row["phase"]
                    for row in losses
                    if row["object"] == duct and row["property"] == 117
                ] == [
                    "valve observation opening station check",
                    "valve observation closing station check",
                ]
                assert all(row["at"] for row in losses)
                assert recorded["missed_control_polls"] == []
            else:
                recorded = await running.observe(service, request)
            outcome = recorded["comparison"]
            assert recorded["read_only"] and not recorded["authorizes_transfer"]
            assert outcome["status"] == "matched", outcome
            assert outcome["discharge_observation"]["status"] == "above-limit"
            if early_taper or low_gain:
                assert recorded["discharge_response"]["profile"] == (
                    "low-gain/1" if low_gain else "early-taper/1"
                )
            assert outcome["settled_reads"] >= 30
            assert not outcome["physical_position_verified"]
            assert "permissions" not in outcome
            assert "network_inputs" not in recorded
            tick.permission_inputs = True
            detail = await running.observe(
                service,
                request.model_copy(
                    update={
                        "operation_id": "heating-permissions",
                        "include_permission_inputs": True,
                        "include_network_inputs": True,
                    }
                ),
            )
            assert detail["comparison"]["status"] == "matched"
            assert detail["network_inputs"]["status"] == "not-coordinated"
            assert detail["network_inputs"]["read_only"] and not detail["network_inputs"]["inputs"]
            assert not detail["comparison"]["permissions"]["inconsistent_reads"]
            assert detail["selectors"]["heat_enable"] == ["binary-value,21", 85]
            assert list(detail["selectors"])[-1] == "closing_clock"
            assert detail["read_only"] and not detail["authorizes_transfer"]
            assert not any(item[0] == "state" for item in peer.events[mark:])
            assert receipt == service.storage.receipt(receipt["intent"]["id"])
            assert peer.files[3] == expected
            if after_connection:
                await after_connection(tick, source, use, receipt, detail, expected)

    await check_receipt(peer, service, target, monkeypatch, result, after_proof=activate)
    assert restore.merged(peer.files)[1].data == MoiIdentity(expected).data
    await original(service, peer, target, "active", source, baseline)
