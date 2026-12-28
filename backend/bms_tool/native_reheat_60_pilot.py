"""Qualification specific to a retained FX floating fan application."""

from bacpypes3.primitivedata import ObjectIdentifier

from .moi_identity import MoiIdentity

MODEL = "FX-PCV1630-0"
FIRMWARE = "6.0.0.0165"
FORMAT = {"acs": 60, "dmcs": 60}
CATALOGUE = "fx-floating-fan-primitives-60/1"


def identity_matches(identity):
    return (
        identity.get("model-name") == MODEL
        and identity.get("vendor-identifier") == 5
        and identity.get("firmware-revision") == FIRMWARE
    )


def selected(options):
    return (
        getattr(options, "heat_proof", None) == "fan-status"
        and getattr(options, "zone_state", False) is True
        and getattr(options, "parallel_fan", False) is True
        and getattr(options, "sampling", None) == "alternating-pulses"
        and not getattr(options, "low_gain", False)
        and not getattr(options, "early_taper", False)
        and getattr(options, "prototype_source", "built-in") == "built-in"
        and getattr(options, "parallel_archive_sha256", None) is None
    )


def retained(identity, files, options):
    """Check both directions to prevent a release-60 file using a release-62 identity."""
    if not getattr(options, "heat_proof", None):
        return False
    app = MoiIdentity(files[3])
    info = app.summary()
    if not identity_matches(identity) and info["format_versions"] != FORMAT:
        return False
    if (
        not identity_matches(identity)
        or not selected(options)
        or app.reader.errors
        or info["format_versions"] != FORMAT
        or info["model"] != MODEL
        or info["name"] != identity["object-name"]
        or str(ObjectIdentifier((8, app.instance))) != identity["device"]
    ):
        raise ValueError("Use the same release-60 floating fan controller and verified backup.")
    return True


def grouped(identity, files, options):
    if not retained(identity, files, options):
        return False
    if not (
        options.combined_observation
        and options.include_occupancy
        and options.fan_history_binding_sha256
    ):
        raise ValueError("Require a combined measurement and all six matching counters.")
    return True


def observation(identity, graph):
    from .native_heat_proof import zone_floating
    from .native_inline_grouped import PROFILE

    return (
        identity_matches(identity)
        and graph.get("profile") == PROFILE
        and graph.get("format") == FORMAT
        and graph.get("primitive_catalogue") == CATALOGUE
        and graph.get("shadow") is True
        and graph.get("controls_outputs") is False
        and graph.get("old_wires_replaced") == 0
        and graph.get("activity_layout", {}).get("record_order") == "parent-first"
        and zone_floating(graph)
    )


def require_installed_timer(storage, intent, counter):
    """Limit same-value checkpoints to an installed FX pair with six unchanged counters."""
    from . import native_inline_grouped as grouped
    from . import native_inline_grouped_valve as valve
    from . import native_parallel_history as history
    from . import native_parallel_valve_history as connection

    identity = intent["identity"]
    graph = intent["compilation"]
    phase = intent["change_kind"]
    evidence = graph.get("fan_history") or {}
    if not identity_matches(identity) or not history.unchanged(evidence.get("measurement", {})):
        raise ValueError("Require the exact FX pilot and all six unchanged totals.")
    timer = evidence["measurement"]["points"]["temporary_occupancy"]
    seconds = timer["saved"]["seconds"]
    if (
        not seconds
        or not timer.get("object")
        or counter.get("object") != timer["object"]
        or counter.get("property") != 33
        or counter.get("saved_seconds") != 0
        or counter.get("application_seconds") != seconds
        or counter.get("live_seconds") != seconds
    ):
        raise ValueError("Check the original FX occupancy time and the isolated zero in storage.")
    if phase == grouped.KIND:
        if evidence.get("profile") == history.UNCHANGED and observation(identity, graph):
            return
    elif phase == valve.KIND:
        source = intent["valve_request"]["observation_receipt_id"]
        original = storage.receipt(source)["intent"]
        if (
            evidence.get("profile") == connection.MATCHED
            and graph.get("heat_proof") == "fan-status"
            and graph.get("controls_outputs") is True
            and graph.get("observation", {}).get("receipt_id") == source == original["id"]
            and original["change_kind"] == grouped.KIND
            and original["identity"] == identity
            and original["target"] == intent["target"]
            and observation(identity, original["compilation"])
        ):
            return
    raise ValueError(
        "Select the installed release-60 floating observation or its valve connection."
    )
