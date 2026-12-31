"""Carry measured fan history through an independently confirmed parallel valve connection."""

from . import native_parallel_history as history
from . import native_parallel_totals as totals
from . import native_preflight_reads as preflight
from .moi_identity import MoiIdentity, seal, sha

MATCHED = "native-parallel-valve-matched/1"


def required(options, graph):
    return options.fan_history_binding_sha256 is not None or "measured_observation_sha256" in graph


def bind(capture, files, options, output, graph, samples):
    if not options.parallel_fan or graph.get("parallel_fan") is not True:
        raise ValueError("Measured fan totals require a parallel fan drawing.")
    if (
        options.capture_id != capture["id"]
        or options.snapshot_sha256 != capture["evidence_sha256"]
        or not capture.get("source_identity_matches")
        or graph["target"] != capture["target"]
        or graph["native_sha256"] != sha(MoiIdentity(output).data)
    ):
        raise ValueError("The selected valve drawing or grouped capture has changed.")
    points, saved, digest = totals.retained(
        files,
        capture["identity"],
        include_occupancy="occupancy_history_object" in graph,
        command_only=graph.get("heat_proof") == "fan-command",
    )
    if len(samples) != 2 or any(set(row) != set(points) for row in samples):
        raise ValueError("The valve history must include all reviewed counters.")
    if any(
        graph["points"].get(k) != points[k] for k in points if k != totals.OCCUPANCY
    ) or graph.get("occupancy_history_object") != points.get(totals.OCCUPANCY):
        raise ValueError("The valve drawing has different fan terminals.")
    history.require_unused_fan(graph, samples)
    if graph.get("heat_proof") == "inline-unused-fan" and samples != [saved, saved]:
        raise ValueError(
            "The saved fan or occupancy counters changed. Recheck the installed drawing."
        )
    binding = options.fan_history_binding_sha256
    if binding:
        observed = history.checked_history(capture, files, samples, binding)
        revised, evidence = history.build(capture, files, observed, output)
    else:
        if "measured_observation_sha256" not in graph or seal(samples) != seal([saved, saved]):
            raise ValueError("The fan has cycled. Compare totals and review the valve again.")
        rows, status = totals.compare(points, saved, samples)
        if status != "matched":
            raise ValueError("The observed valve fan totals differ.")
        observed = totals.binding(capture, digest, rows, status, samples)
        revised = output
        evidence = {
            "profile": MATCHED,
            "measurement": observed,
            "result_sha256": sha(output),
            "result_native_sha256": graph["native_sha256"],
        }
        evidence["evidence_sha256"] = seal(evidence)
    return revised, {
        **graph,
        "fan_history": evidence,
        "native_sha256": sha(MoiIdentity(revised).data),
        "expanded_increase": len(MoiIdentity(revised).data) - len(MoiIdentity(files[3]).data),
    }


async def review(native, session, options, capture, files, output, graph):
    points, _, _ = totals.retained(
        files,
        capture["identity"],
        include_occupancy="occupancy_history_object" in graph,
        command_only=graph.get("heat_proof") == "fan-command",
    )
    missed = []
    with preflight.scope(session, preflight.FAN_TOTALS, missed):
        samples = await totals.sample_pair(native, session, capture["identity"], points)
    return (*bind(capture, files, options, output, graph, samples), missed)


def replay(storage, body, options, files, output, graph):
    proof = body["compilation"].get("fan_history")
    if not required(options, graph):
        if (
            "fan_history" in body["compilation"]
            or "fan_history_confirmed" in body
            or "fan_history_preflight" in body
        ):
            raise ValueError("Unselected valve fan history.")
        return output, graph
    source, stored = storage.load(options.capture_id)
    if (
        files != stored
        or source["identity"] != body["identity"]
        or not isinstance(proof, dict)
        or not isinstance(proof.get("measurement"), dict)
        or not isinstance(proof["measurement"].get("samples"), list)
    ):
        raise ValueError("The valve capture or its fan history changed.")
    if "backup_id" in body:
        history.confirm_recorded(body, proof)
    payload, rebuilt = bind(source, files, options, output, graph, proof["measurement"]["samples"])
    if proof != rebuilt["fan_history"]:
        raise ValueError("The confirmed valve fan data changed.")
    return payload, rebuilt


def verify_counters(files, proof, *, restoring=False):
    """Bind saved selectors to the independently verified terminals on a connected drawing."""
    from bacpypes3.primitivedata import ObjectIdentifier

    from .native_snapshot_restore import current_guard, records

    app = MoiIdentity(files[3])
    entries = current_guard(files)[1]
    items = records(app)
    include = totals.OCCUPANCY in proof["measurement"]["points"]
    counters = history.history_classes(proof["measurement"]) if include else totals.POINTS
    for name, cid in counters.items():
        point = proof["measurement"]["points"][name]
        instance = int(ObjectIdentifier(point["object"])[1])
        item = items.get(cid << 22 | instance)
        if not item or app.reader.scalar(item, 75) != point["object"]:
            raise ValueError("The installed fan terminal differs from the measured drawing.")
        for field, pid in totals.FIELDS.items():
            saved = [
                row["value"]
                for row in entries
                if (row["class"], row["instance"], row["property"]) == (cid, instance, pid)
            ]
            expected = point["live"][field]
            if len(saved) != 1 or (saved[0] > expected if restoring else saved[0] != expected):
                raise ValueError("Recheck the installed fan totals and the selected recovery.")


class _Retained:
    """Reconstruct a confirmed application with no live connection or command methods."""

    def __init__(self, storage):
        self.storage = storage

    def restore_source(self, body):
        from .native_snapshot_restore import source

        return source(self.storage, body)

    @staticmethod
    def target(options):
        return options.model_dump(include={"address", "router", "dnet"})


def parent_capture(storage, intent):
    source = storage.receipt(
        intent["valve_request"]["observation_receipt_id"], include_events=False
    )
    trial = source["intent"]
    if (
        source["pending"]
        or trial["target"] != intent["target"]
        or trial["identity"] != intent["identity"]
        or trial["id"] != intent["compilation"]["observation"]["receipt_id"]
        or trial.get("grouped_request", {}).get("parallel_fan") is not True
    ):
        raise ValueError("Select the original source of the verified parallel observation.")
    return trial["review_capture_id"]


def installed(storage, intent, result):
    from . import native_inline_grouped_valve as valve

    if (
        result.get("native_sha256") != intent["native_payload_sha256"]
        or result.get("receipt_id") != intent["id"]
        or result.get("system_status") != 0
        or result.get("intent_sha256") != intent["evidence_sha256"]
        or intent["compilation"].get("controls_outputs") is not True
        or "fan_history" not in intent["compilation"]
    ):
        raise ValueError("The parallel control receipt is incomplete.")
    _, files = storage.load(result["verification_capture_id"])
    native = _Retained(storage)
    if valve.verify(native, intent, files) != result["preservation"]:
        raise ValueError("The preserved valve program differs from its readback.")
    return files[3]
