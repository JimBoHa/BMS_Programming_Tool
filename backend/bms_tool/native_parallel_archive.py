"""Resolve a local fan drawing from the retained application and parameter files."""

from bacpypes3.primitivedata import ObjectIdentifier

from .moi_application import _atomic
from .moi_identity import MoiIdentity, seal, sha
from .moi_parameters import ParameterApplication
from .native_inline_monitor import single
from .native_inline_primitives import VERSION, supports
from .native_inputs import NativeInputInventory
from .native_parallel_follower import follower_inputs
from .native_parallel_inputs import _inputs
from .native_parallel_reheat import topology
from .native_parameter_qualification import qualify_parameter_additions

PROFILE = "native-parallel-archive/1"
DRAFTS = {
    "relay": "native-parallel-reheat-draft/1",
    "variable-speed": "native-variable-speed-reheat-draft/1",
    "zone-state": "native-zone-state-reheat-draft/1",
    "follower": "native-follower-reheat-draft/1",
}


def _selection(app, graph):
    # A named remote input must never fall through to a local relay drawing.
    remote = [b for b in graph["blocks"] if (b.get("name") or "").startswith("MSTR")]
    if remote:
        block = single(
            (b for b in remote if b["name"] == "MSTRFAN-C"), "Check the saved master fan input."
        )
        links = app.reader.records[block["ref"]]["properties"].get(748, {}).get("tags", [])
        if len(links) != 4:
            raise ValueError("Check the saved master device reference.")
        instance = int(_atomic(links[3], ObjectIdentifier)[1])
        _, bindings = follower_inputs(app, graph, instance)
        return "follower", {"master_instance": instance}, bindings
    if any(r["class_id"] == 241 and app.reader.scalar(r, 2390) == "SF-O" for r in app.records):
        return "variable-speed", {"variable_speed": True}, {}
    matches = []
    for mode, settings in (("relay", {}), ("zone-state", {"zone_state": True})):
        try:
            topology(app, graph, **settings)
        except ValueError:
            continue
        matches.append((mode, settings, {}))
    return single(matches, "Expected one verified fan request path to the relay.")


def _trace(snapshot, files):
    image, merge = ParameterApplication(files[3], files[11], files[12]).compile()
    app = MoiIdentity(image)
    identity = snapshot["identity"]
    if (
        app.reader.errors
        or app.summary()["model"] != identity["model-name"]
        or app.summary()["format_versions"] != {"acs": 62, "dmcs": 62}
        or snapshot["device"] != f"device,{app.instance}"
        or identity["device"] != snapshot["device"]
    ):
        raise ValueError("The application and captured controller must match.")
    local, _ = _inputs(NativeInputInventory(app))
    contacts = [p for p in local.values() if p["name"] == "SF-S"]
    switch = single(contacts, "Expected one assigned local SF-S current input.")
    root = single((r for r in app.records if r["class_id"] == 575), "Expected one root.")
    graph = app.reader.diagram(app.reader.scalar(root, 32527), retained_activity_refs=True)
    mode, options, links = _selection(app, graph)
    physical, _ = topology(app, graph, **options)
    trace = {}
    for k in ("fan_command", "fan_status", "duct", "valve"):
        row = physical[k]
        trace[k] = {
            "name": app.reader.scalar(row, 2390),
            "object": app.reader.scalar(row, 75),
            "terminal": app.reader.scalar(row, 31),
        }
    if switch["object"] != trace["fan_status"]["object"]:
        raise ValueError("The saved contact and the fan proof source must agree.")
    for key, count, cls in (("fan_status", 0, 556), ("fan_command", 1, 555)):
        block = single(
            (
                b
                for b in graph["blocks"]
                if b["class_id"] == cls and b["name"] == trace[key]["name"]
            ),
            "Expected a single local fan block.",
        )
        if sum(w["target_ref"] == block["ref"] for w in graph["connections"]) != count:
            raise ValueError("The fan output or independent proof input has a competing source.")
    qualify_parameter_additions(app.source, merge)
    return {
        "fan_mode": mode,
        "draft_profile": DRAFTS[mode],
        "points": trace,
        "master_bindings": links,
        "master_instance": options.get("master_instance"),
        "effective_sha256": sha(app.data),
        "inputs_sha256": {str(i): sha(files[i]) for i in (3, 11, 12)},
    }


def archive_fan(snapshot, files):
    """Supplement original record inspection without granting any transfer capability."""
    if (
        snapshot.get("source_identity_matches") is not True
        or not supports(snapshot.get("identity") or {})
        or not {3, 11, 12}.issubset(files)
    ):
        return None
    report = {
        "profile": PROFILE,
        "capture_id": snapshot["id"],
        "snapshot_sha256": snapshot["evidence_sha256"],
        "target": {**snapshot["target"], "device": snapshot["device"]},
        "primitive_catalogue": VERSION,
        "physical_proof_verified": False,
        "production_transfer_qualified": False,
        "controller_queries": False,
    }
    try:
        original = MoiIdentity(files[3])
        if original.reader.errors or not any(
            (r["class_id"], original.reader.scalar(r, 2390)) in ((239, "SF-C"), (241, "SF-O"))
            for r in original.records
        ):
            return None
        report.update(_trace(snapshot, files))
    except ValueError as exc:
        return {**report, "available": False, "reason": str(exc)}
    except (IndexError, KeyError, TypeError, OverflowError):
        return {**report, "available": False, "reason": "The saved fan path is incomplete."}
    return {**report, "available": True, "binding_sha256": seal(report)}


def verified_selection(snapshot, files, binding):
    report = archive_fan(snapshot, files)
    if not report or not report["available"] or report["binding_sha256"] != binding:
        raise ValueError("Reopen the selected archive and check its fan wiring before review.")
    return report
