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
