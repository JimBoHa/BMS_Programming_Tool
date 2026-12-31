"""Only a specifically selected inline installation may use this legacy layout."""

from itertools import product

import pytest
from bms_tool.native_heat_proof import InlineWithFanObjects, pair
from bms_tool.native_inline_grouped_readback import compare_control, selected_proof
from bms_tool.native_inline_primitives import catalogue
from bms_tool.native_parallel_history import require_unused_fan

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_inline_grouped_readback import control
from .test_native_parallel_reheat import FIRST, fan_permit, sample

MODE = "inline-unused-fan"


class Drawing(InlineWithFanObjects):
    heat_proof = MODE
    native_release = 62


def test_exported_gate_uses_airflow_and_temperature_only():
    files = sample()
    compiler = Drawing(files, catalogue(files[3]), FIRST)
    names, permit = fan_permit(compiler)
    for request, contact, thermal, airflow in product(
        [0, 1, None], [0, 1, None], [True, False], [True, False]
    ):
        assert permit(
            {
                compiler.fan_signals["fan_request"]: request,
                compiler.fan_signals["fan_proof"]: contact,
                (names["Inline valid discharge permit"], 85): thermal,
                (names["Inline proven average airflow"], 85): airflow,
            }
        ) == (airflow and thermal)
    assert "Inline mean above lockout setting" in names


def test_only_the_valve_connection_changes_with_unused_points():
    observed, connected, r = pair(sample(), FIRST, mode=MODE, zone=False, low_gain=True)
    assert observed != connected
    assert r["observation"]["old_wires_replaced"] == 0
    assert r["control"]["old_wires_replaced"] == 1
    assert r["observation"]["points"] == r["control"]["points"]
    assert {"fan_command", "fan_status"}.issubset(r["control"]["points"])
    assert r["control"]["retained_fan_objects"] is True
    assert "fan_converters" not in r["control"]
    assert r["observation_readback"]["signals"]["heat_proof"] == MODE
    assert not r["production_transfer_qualified"]
    with pytest.raises(ValueError):
        pair(sample(), FIRST, mode=MODE, zone=True)


def test_zero_history_does_not_select_a_profile_and_live_proof_blocks_it():
    row = {"fan_status": {"changes": 0, "seconds": 0}}
    guard = {"heat_proof": MODE, "retained_fan_objects": True}
    require_unused_fan(guard, [row, row])
    for changes, seconds in [(1, 0), (0, 1), (8, 9744)]:
        used = {"fan_status": {"changes": changes, "seconds": seconds}}
        with pytest.raises(ValueError, match="recorded proof"):
            require_unused_fan(guard, [used, used])
        with pytest.raises(ValueError, match="recorded proof"):
            require_unused_fan(guard, [row, used])
    with pytest.raises(ValueError):
        require_unused_fan({"heat_proof": MODE}, [row, row])
    default = {"heat_proof": "fan-status"}
    require_unused_fan(default, [row, row])
    assert default == {"heat_proof": "fan-status"}


def test_readback_rejects_heat_at_threshold_and_wrong_signal_selection():
    rows = control()
    for r in rows:
        r.update(permit=False, proposed_valve=0.0, mean=30.0)
    selectors = set(rows[0]) - {"requested", "received"}
    assert compare_control(rows, selectors, heat_proof=MODE)["status"] == "matched"
    rows[33]["permit"] = True
    assert compare_control(rows, selectors, heat_proof=MODE)["errors"]["unsafe_permission"] == 1
    for ready, mean in product([True, False], [0, 29.9, 30, 30.01, 300]):
        assert selected_proof(dict(ready=ready, mean=mean, threshold=30), MODE) == (
            ready and mean > 30
        )
    with pytest.raises(ValueError):
        compare_control(rows, selectors | {"fan_contact", "fan_proven"}, heat_proof=MODE)


@pytest.mark.asyncio
@pytest.mark.parametrize("used", [False, True])
async def test_linked_peer_checks_history_before_any_transfer(native_link, monkeypatch, used):
    from bms_tool.native_snapshot_restore import merged

    from . import test_native_parallel_occupancy_history as occupancy
    from . import test_native_parallel_totals as counters

    setup = counters.target_with_counter

    async def target(link):
        values = await setup(link, model="MS-VMA1630-0")
        peer, _, _, history, _ = values
        if not used:
            peer.files[12] = peer.files[12][:-10] + occupancy.slot(0) * 2
            history[3, 15] = [0]
            history[3, 33] = [0]
        return values

    monkeypatch.setattr(counters, "target_with_counter", target)
    peer, _, _, service, _ = native_link
    plan = occupancy.exercise(
        native_link,
        monkeypatch,
        combined=True,
        unchanged=True,
        interlock={"heat_proof": MODE, "low_gain": True},
    )
    if used:
        with pytest.raises(ValueError, match="recorded proof"):
            await plan
        assert ("state", "start-restore") not in peer.events
        return
    req, review, expected, _ = await plan
    original = dict(peer.files)
    assert not review["compilation"]["controls_outputs"]
    assert review["compilation"]["retained_fan_objects"]
    installed = await occupancy.group.install(service, review, True)
    assert installed["result"]["status"] == "verified", installed["result"].get("error")
    assert installed["result"]["fan_history_readback"]["matched"]
    assert (
        occupancy.group.grouped.reconstruct(service, installed["intent"])
        == expected
        == peer.files[3]
    )
    connected = await connect_installed(native_link, monkeypatch, req, installed)
    recovery = merged(original)[0]
    peer.decode_image(recovery)
    restore = await occupancy.paired.return_plan(service, req, connected)
    returned = await occupancy.paired.apply_return(service, restore)
    assert returned["result"]["status"] == "verified"
    assert returned["result"]["fan_history_readback"]["matched"]
    assert peer.files[3] == recovery


async def connect_installed(link, monkeypatch, source, installed):
    from bms_tool import native_inline_grouped_valve as valve
    from bms_tool.moi_identity import MoiIdentity

    from .test_native_inline_grouped import capture
    from .test_native_inline_grouped_readback import check_receipt

    peer, _, _, service, target = link
    it = installed["intent"]
    peer.grouped_settings = {v["object"]: k for k, v in it["compilation"]["new_avs"].items()}
    controlled, local = valve.draft.from_captures(
        service,
        valve.draft.RetainedDraft(
            **target,
            capture_id=source.capture_id,
            snapshot_sha256=source.snapshot_sha256,
            operation_id="review-inline-with-unused-points",
            parallel_fan=True,
            first_instance=source.first_instance,
            heat_proof=MODE,
            low_gain=True,
            prototype_source="built-in",
            layout="ordered-activities",
            sampling="alternating-pulses",
            purpose="control",
            include_identifier_counts=True,
        ),
    )
    receipts = []

    async def connect(proof, tick):
        peer.budget[1292] = len(MoiIdentity(peer.files[3]).records) + 31
        retained = await capture(service, target, "observed-inline-unused")
        opts = valve.ValveReview(
            **target,
            **retained,
            observation_receipt_id=it["id"],
            operation_id="connect-inline-unused-fan",
            parallel_fan=True,
            low_gain=True,
            routed_valve_reads=True,
            control_draft_sha256=local["review_sha256"],
            observation_sha256=proof["evidence_sha256"],
        )
        review = await valve.review(service, opts)
        assert len(review["compilation"]["connections"]) == 1
        assert not review["compilation"]["added_objects"]
        assert review["compilation"]["retained_fan_objects"] is True
        peer.decode_image(controlled)
        req = valve.ValveApply(
            operation_id="apply-reviewed-valve",
            token=review["token"],
            review_sha256=review["review_sha256"],
            valve_connection_confirmed=True,
            application_transfer_confirmed=True,
            fan_history_confirmed=True,
        )
        end = await service.apply_reviewed(req, default_edit=False, inline_kind=valve.KIND)
        assert end["result"]["status"] == "verified", end["result"].get("error")
        assert end["result"]["fan_history_readback"]["matched"]
        assert valve.reconstruct(service, end["intent"]) == peer.files[3] == controlled
        receipts.append(end)
        tick.connected_valve = True

    await check_receipt(
        peer,
        service,
        target,
        monkeypatch,
        installed,
        method="controller-time",
        centered=True,
        routed=True,
        after_proof=connect,
    )
    (end,) = receipts
    return end
