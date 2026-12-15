"""A compatible historic observation cannot supersede the current PID settings."""

import struct

import pytest
from bacpypes3.primitivedata import Boolean, Real
from bms_tool import native_inline_sampling_proof as proof
from bms_tool import native_snapshot_restore as restore
from bms_tool.moi_identity import MoiIdentity
from bms_tool.mstp import header_crc
from bms_tool.native_inline_monitor import record
from bms_tool.native_inputs import archive, encoded

from .test_native_applications import native_link as native_link  # noqa: F401
from .test_native_fan_cycle_history import stored


def tuned(*, band=5.0, seconds=200.0, period=45.0, updated=True, cycles=0, **options):
    files = stored(change=(2 * cycles,) * 2, elapsed=(60 * cycles,) * 2, **options)
    app = MoiIdentity(files[3])
    props = {3413: encoded(Boolean(updated))}
    for pid, original, current in [(3414, 5, band), (3415, 200, seconds), (3545, 45, period)]:
        props[pid] = encoded(Real(original))
        files[11] += struct.pack(
            ">HIHBBHHH", 16, 252 << 22 | 909, pid, 0xEF, 4, 252, len(files[12]), 0
        )
        raw = struct.pack(">f", current)
        files[12] += raw + bytes([header_crc(raw) ^ 255])
    pid_block = record(252, 909, 252, "controller/loop", props)
    rows = [app.data[r["offset"] : r["end_offset"]] for r in app.records]
    files[3] = archive(app, [*rows, pid_block])
    return files


@pytest.mark.parametrize("model", ["MS-VMA1630-0", "FX-PCV1630-0"])
def test_fan_history_binds_tuning_to_verified_return_without_changing_review(model):
    before = tuned(model=model)
    current = tuned(band=4.75, seconds=257, cycles=3, model=model)
    originals = before.copy(), current.copy()
    result = proof.completed_fan_cycles(before, current, returned=before)
    assert result["cycles"] == 3
    assert result["updated_prac_parameters"] == [
        {"object": "252,909", "property": 3414, "returned": 5.0, "current": 4.75},
        {"object": "252,909", "property": 3415, "returned": 200.0, "current": 257.0},
    ]
    assert originals == (before, current)
    with pytest.raises(ValueError, match="changed"):
        restore.fresh_current(before, current)
    with pytest.raises(ValueError, match="observations"):
        proof.completed_fan_cycles(before, current)


@pytest.mark.parametrize(
    "change",
    [
        {"period": 46},
        {"cycles": 0},
        {"band": -2},
        {"seconds": 0},
        {"updated": False},
        {"contact": 3},
        {"bad_order": True},
    ],
)
def test_settings_cannot_hide_motion_or_application_change(change):
    before = tuned(updated=change.get("updated", True))
    current = tuned(**{"band": 3.5, "cycles": 1, **change})
    with pytest.raises(ValueError):
        proof.completed_fan_cycles(before, current, returned=before)


def test_foreign_return_cannot_account_for_an_intervening_setting_change():
    with pytest.raises(ValueError, match="observations"):
        proof.completed_fan_cycles(tuned(), tuned(cycles=1, band=4.25), returned=tuned(seconds=100))


async def test_tuning_survives_observation_and_recovery(native_link, monkeypatch):
    from . import test_native_parallel_grouped as grouped

    peer, _, _, service, target = native_link
    prepare, trial = grouped.prepare, grouped.peer_tools.trial
    common = {"source": grouped.joined, "model": "FX-PCV1630-0"}

    def initial(controller, **kwargs):
        prepare(controller, **kwargs)
        controller.files = tuned(**common)

    async def after_cycle(native, controller, route, mode, *args, **kwargs):
        result = await trial(native, controller, route, mode, *args, **kwargs)
        if mode == "airflow-30":
            changed = tuned(**common, band=3.25, cycles=2)
            assert controller.files[11] == changed[11]
            controller.files[12] = changed[12]
            assert restore.merged(controller.files)[1].data == restore.merged(changed)[1].data
        return result

    monkeypatch.setattr(grouped, "prepare", initial)
    monkeypatch.setattr(grouped.peer_tools, "trial", after_cycle)
    result, source, image = await grouped.installed(native_link, monkeypatch, paired=True)
    tests = result["intent"]["compilation"]["sampling_proof"]
    history = tests["airflow"]["intervening_fan_cycles"]
    assert history["updated_prac_parameters"] == [
        {"object": "252,909", "property": 3414, "returned": 5.0, "current": 3.25}
    ]
    await grouped.peer_tools.original(service, peer, target, "reopen-prac", source, image)
    app = restore.merged(peer.files)[1]
    assert app.reader.scalar(restore.records(app)[252 << 22 | 909], 3414) == 3.25
