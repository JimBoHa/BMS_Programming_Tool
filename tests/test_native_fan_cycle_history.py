"""A paired fan cycle may change runtime history between two fully returned trials."""

import struct

import pytest
from bms_tool import native_inline_sampling_proof as proof
from bms_tool import native_snapshot_restore as restore
from bms_tool.mstp import header_crc

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_parallel_reheat import sample


def stored(model="MS-VMA1630-0", *, change=(0, 0), elapsed=(0, 0), omit=None, **options):
    files = sample(model, **options).copy()
    for index, (cid, kind, instance) in enumerate(((239, 4, 813), (242, 3, 812))):
        for pid, count in ((15, 100 + change[index]), (33, 1000 + elapsed[index])):
            if (cid, pid) == omit:
                continue
            files[11] += struct.pack(
                ">HIHBBHHH", 16, kind << 22 | instance, pid, 0x6F, 2, cid, len(files[12]), 0
            )
            raw = count.to_bytes(4, "big")
            files[12] += raw + bytes([header_crc(raw) ^ 255])
    return files


@pytest.mark.parametrize("model", ["MS-VMA1630-0", "FX-PCV1630-0"])
def test_only_the_completed_cycle_is_eligible_for_historical_comparison(model):
    before = stored(model)
    later = stored(model, change=(2, 2), elapsed=(300, 298))
    first, second = restore.merged(before)[1], restore.merged(later)[1]
    old, new = before.copy(), later.copy()
    result = proof.completed_fan_cycles(before, later)
    assert result["cycles"] == 1
    assert result["fan_command"]["elapsed_delta"] == 300
    assert result["fan_status"]["elapsed_delta"] == 298
    assert result["fan_status"]["point"] == "binary-input,812"
    assert result["fan_command"]["point"] == "binary-output,813"
    assert proof.application_shape(first) != proof.application_shape(second)
    assert before == old and later == new
    with pytest.raises(ValueError, match="changed"):
        restore.fresh_current(later, before)


@pytest.mark.parametrize(
    "changes,elapsed",
    [
        ((-2, -2), (300, 301)),
        ((1, 1), (20, 20)),
        ((2, 4), (11, 11)),
        ((2, 2), (19, -1)),
        ((2, 2), (0, 0)),
        ((2, 2), (40, 0)),
        ((0, 0), (21, 21)),
        ((0, 0), (0, 0)),
    ],
)
def test_counters_alone_do_not_establish_a_complete_fan_cycle(changes, elapsed):
    with pytest.raises(ValueError):
        proof.completed_fan_cycles(stored(), stored(change=changes, elapsed=elapsed))


@pytest.mark.parametrize("omit", [(242, 15), (242, 33), (239, 15), (239, 33)])
def test_history_requires_an_independent_saved_slot_for_each_counter(omit):
    with pytest.raises(ValueError):
        proof.completed_fan_cycles(stored(), stored(change=(2, 2), elapsed=(300, 301), omit=omit))


@pytest.mark.parametrize(
    "other",
    [{"wrong_polarity": True}, {"contact": 3}, {"model": "FX-PCV1630-0"}, {"bad_order": True}],
)
def test_a_complete_cycle_cannot_cover_another_program_or_fan_change(other):
    with pytest.raises(ValueError):
        proof.completed_fan_cycles(stored(), stored(change=(2, 2), elapsed=(300, 298), **other))


async def test_completed_cycle_between_two_verified_udp_trials(native_link, monkeypatch):
    from . import test_native_parallel_grouped as grouped

    peer, _, _, service, target = native_link
    prepare, trial = grouped.prepare, grouped.peer_tools.trial

    def after_start(controller, **kwargs):
        prepare(controller, **kwargs)
        controller.files = stored("FX-PCV1630-0", source=grouped.joined)

    async def exercise(native, controller, route, mode, *args, **kwargs):
        rid = await trial(native, controller, route, mode, *args, **kwargs)
        # The peer runs a complete fan cycle between two finished tests.
        steps = 1 if mode == "clock-30" else 2
        prior = stored(
            "FX-PCV1630-0",
            source=grouped.joined,
            change=(2 * (steps - 1),) * 2,
            elapsed=(300 * (steps - 1), 298 * (steps - 1)),
        )
        assert restore.merged(controller.files)[1].data == restore.merged(prior)[1].data
        controller.files = stored(
            "FX-PCV1630-0",
            source=grouped.joined,
            change=(2 * steps,) * 2,
            elapsed=(300 * steps, 298 * steps),
        )
        return rid

    monkeypatch.setattr(grouped, "prepare", after_start)
    monkeypatch.setattr(grouped.peer_tools, "trial", exercise)
    result, source, original = await grouped.installed(native_link, monkeypatch)
    trials = result["intent"]["compilation"]["sampling_proof"]
    for mode in ("clock", "airflow"):
        cycle = trials[mode]["intervening_fan_cycles"]
        assert cycle["cycles"] == 1
        assert cycle["fan_status"]["elapsed_delta"] == 298
    assert trials["airflow"]["intervening_fan_cycles"]["fan_command"]["changes"] == 104
    await grouped.peer_tools.original(service, peer, target, "after-cycles", source, original)
