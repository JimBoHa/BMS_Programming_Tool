"""Migrate the original grouped parallel sequence to current-switch-only permission."""

import gzip
from functools import partial

from bacpypes3.primitivedata import ObjectIdentifier, Unsigned
from pydantic import Field, StrictBool

from . import native_heat_proof as proof
from . import native_inline_draft as draft
from . import native_inline_grouped as grouped
from . import native_inline_grouped_readback as readback
from . import native_inline_shadow as shadow
from . import native_parallel_sequence as legacy
from . import native_parallel_totals as totals
from . import native_snapshot_restore as restore
from . import native_valve_prefix as prefix
from . import native_valve_response_change as response
from .models import StrictModel
from .moi_identity import MoiIdentity, sha

PROFILE = "native-parallel-proof-revision/1"


class PriorParallel(StrictModel):
    capture_id: restore.Identifier
    snapshot_sha256: restore.Hash
    first_instance: int = Field(strict=True, ge=1, le=4194302)
    connected: StrictBool
    last_restore_time: str = Field(min_length=1, max_length=80)


def effective_source(original, current):
    """Rebase only the original drawing. Reproduce the installed sequence before accepting it."""
    source, base, *_ = restore.merged(original)
    installed = restore.merged(current)[1]
    live = restore.records(installed)
    data = bytearray(base.data)
    # A prior transfer can have folded the calibration into File 3. Carry its
    # existing value at the original sensor only, never a synthetic default.
    for key, record in restore.records(base).items():
        if record["class_id"] != 570 or 3506 not in record["properties"]:
            continue
        if key not in live:
            raise ValueError("The original calibration object is missing.")
        value = restore.value_bytes(installed, live[key], 3506)
        prop = record["properties"][3506]
        start, end = prop["value_start_offset"], prop["value_end_offset"]
        if end - start != len(value):
            raise ValueError("Calibration types differ.")
        data[start:end] = value
    if data != base.data:
        source = gzip.compress(bytes(data), mtime=0) if base.compressed else bytes(data)
    return {**current, 3: source}, installed


def drawings(original, current, first, connected):
    source, live = effective_source(original, current)
    old, metadata = legacy.compile_parallel(source, first, purpose="observe", low_gain=True)
    expected = old
    if connected:
        expected, _ = legacy.compile_parallel(source, first, purpose="control", low_gain=True)
    if MoiIdentity(expected).data != live.data:
        raise ValueError("The effective application is not the exact prior parallel drawing.")
    prior = {
        **metadata["compilation"],
        "parallel_fan": True,
        "controls_outputs": False,
        "profile": grouped.PROFILE,
    }
    _, image, report = proof.pair(source, first, mode="fan-status", zone=False, low_gain=True)
    new = report["control"]
    candidate = MoiIdentity(image)
    if (
        any(prior[k] != new[k] for k in ("new_avs", "points", "root_ref"))
        or {k: v for k, v in prior["valve_wiring"].items() if k not in ("command", "permit")}
        != {k: v for k, v in new["valve_wiring"].items() if k not in ("command", "permit")}
        or new["old_wires_replaced"] != 1
        or new["heat_proof"] != "fan-status"
        or restore.merged({**current, 3: image})[1].data != candidate.data
    ):
        raise ValueError("Terminal mapping, public limits or saved parameters differ.")
    before, after = restore.records(live), restore.records(candidate)
    for key, item in restore.records(restore.merged(source)[1]).items():
        if item["class_id"] not in (127, 575) and (
            before[key]["sha256"] != item["sha256"] or after[key]["sha256"] != item["sha256"]
        ):
            raise ValueError("A retained record changed.")
    identifiers = draft.compare_identifiers(current[3], image)
    added = sorted(set(new["added_objects"]) - set(prior["added_objects"]))
    removed = sorted(set(prior["added_objects"]) - set(new["added_objects"]))
    if (
        len(added) != identifiers["added"]
        or len(removed) != identifiers["removed"]
        or len(added) >= len(removed)
        or len(after) - len(before) != len(added) - len(removed)
    ):
        raise ValueError("Unexpected internal object changes.")
    return image, {
        "prior_parallel": {
            "profile": PROFILE,
            "connected": connected,
            "selectors": readback.selection(old, prior)["control"],
            "operating_profile": {
                k: prior[k]
                for k in (
                    "profile",
                    "parallel_fan",
                    "points",
                    "controls_outputs",
                    "shadow",
                    "old_wires_replaced",
                    "activity_layout",
                )
            },
            "removed": removed,
        },
        "paired_observation": {**report["observation"], "profile": grouped.PROFILE},
        "selectors": report["observation_readback"]["signals"]["control"],
        "native_sha256": sha(candidate.data),
        "expanded_increase": len(candidate.data) - len(live.data),
        "original_record_count": len(before),
        "added_objects": added,
        "identifier_counts": identifiers,
        "root": new["root_ref"],
        "connections": report["connection_review"],
        "field_execution_verified": False,
        **{
            k: new[k]
            for k in (
                "parallel_fan",
                "heat_proof",
                "zone_state",
                "points",
                "controls_outputs",
                "new_avs",
                "discharge_response",
            )
        },
    }


def compile_revision(native, options, identity, files):
    prior = options.prior_parallel
    if (
        identity["model-name"] != "MS-VMA1630-0"
        or identity["firmware-revision"] != "6.2.0.1054"
        or options.previous_valve is not None
        or options.recovered_valve_receipt_id
        or options.observation_receipt_id
        or options.early_taper
        or not options.low_gain
        or not options.parallel_fan
        or not options.routed_valve_reads
        or not options.slow_routed_transfer
        or not options.verify_first_block
        or not options.fan_history_binding_sha256
        or options.capture_id == prior.capture_id
        or sha(MoiIdentity(files[3]).data) != options.observation_sha256
    ):
        raise ValueError("This revision requires the installed routed parallel fan profile.")
    original, source = native.storage.load(prior.capture_id)
    if (
        original["target"] != native.target(options)
        or original["identity"] != identity
        or original["evidence_sha256"] != prior.snapshot_sha256
        or not original["source_identity_matches"]
    ):
        raise ValueError("The original application, identity or route differs.")
    output, graph = drawings(source, files, prior.first_instance, prior.connected)
    if sha(output) != options.control_draft_sha256:
        raise ValueError("The revised valve differs from the selected control draft.")
    points, _, _ = totals.retained(files, identity, include_occupancy=True)
    return output, {
        **graph,
        **grouped.spacing(options, True),
        "target": original["target"],
        "observation": {
            "last_restore_time": prior.last_restore_time,
            "prior_native_sha256": options.observation_sha256,
        },
        "control_draft_sha256": options.control_draft_sha256,
        "occupancy_history_object": points[totals.OCCUPANCY],
        "routed_valve_reads": True,
        "block_readback_policy": prefix.policy(True, True, True),
    }


async def capacity(native, session, identity, graph):
    async def read(pid):
        return int(await native.input_atomic(session, identity["device"], pid, Unsigned))

    floor, used, maximum, free = (
        await read(787),
        await read(1292),
        await read(1291),
        await read(863),
    )
    prior = graph["prior_parallel"]
    added, removed = graph["added_objects"], prior["removed"]
    count = graph["original_record_count"]
    projected = max(used, count) + len(added) - len(removed)
    if (
        not 1 <= floor <= min(int(ObjectIdentifier(oid)[1]) for oid in added)
        or not count - 1 <= used < maximum
        or not 0 < projected * 100 <= maximum * 85
        or free <= max(0, graph["expanded_increase"])
    ):
        raise ValueError("The revised drawing exceeds the live allocator or memory budget.")
    return {
        "allocator": floor,
        "allocated": used,
        "maximum": maximum,
        "projected": projected,
        "free_object_memory_before": free,
        "runtime_fit_proven": False,
    }


async def guard(native, session, identity, graph):
    prior, evidence = graph["prior_parallel"], graph["observation"]
    source = {
        "identity": identity,
        "compilation": prior["operating_profile"],
        "target": graph["target"],
    }
    misses = []

    async def station():
        if await readback.identity(native, session, source) != evidence["last_restore_time"]:
            raise ValueError("The prior application restarted. Review again.")
        return await capacity(native, session, identity, graph)

    before = await station()
    await shadow.confirm_absence(native, session, graph["added_objects"])
    selectors = prior["selectors"]
    assess = partial(
        readback.assessment({"discharge_response": graph["discharge_response"]}),
        connected=prior["connected"],
        routed=True,
    )
    rows = await readback.control_trace(native, session, selectors, missed=misses, assess=assess)
    summary = assess(rows, selectors, missed=misses)
    response.check_idle(rows, summary)
    if summary["unfilled_reads"] or any(row["fan_contact"] or row["fan_command"] for row in rows):
        raise ValueError("Confirm an idle parallel unit throughout the prior control trace.")
    after = await station()
    if any(before[k] != after[k] for k in ("allocated", "allocator", "maximum")):
        raise ValueError("The allocation changed during review.")
    native.path._guard(session)
    return {
        "capacity": after,
        "response": summary,
        "confirmed_absent": len(graph["added_objects"]),
        "last_restore_time": evidence["last_restore_time"],
        "missed_control_polls": misses,
        "idle_reads": len(rows),
    }
