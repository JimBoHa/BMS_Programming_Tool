"""Read a CV controller's assigned Device identity from its original saved settings."""

from bacpypes3.primitivedata import ObjectIdentifier

from .moi_identity import MoiIdentity
from .moi_parameters import ParameterApplication


def supported_assignment(summary, identity):
    versions = summary.get("format_versions") or {}
    releases = {"10.0.0.2125": (66, 65), "11.0.2.8": (67, 65)}
    return (
        identity.get("vendor-identifier") == 5
        and identity.get("model-name") == summary.get("model") == "M4-CVM03050-0"
        and summary.get("root_class") == 194
        and summary.get("root_ref") == "8-1"
        and releases.get(identity.get("firmware-revision"))
        == (versions.get("acs"), versions.get("dmcs"))
        and (summary.get("instance") == 1 or summary.get("name") == identity.get("object-name"))
    )


def assigned_application(files, identity):
    original = MoiIdentity(files[3])
    summary = original.summary()
    device = ObjectIdentifier(identity["device"])
    if (
        not supported_assignment(summary, identity)
        or int(device[0]) != 8
        or not 1 <= device[1] <= 4194302
        or device[1] == original.instance
    ):
        raise ValueError("The supplied controller identity has no qualified saved assignment.")

    # The compiler addresses root settings by the original logical reference. Materialize
    # the candidate header in memory, then require the saved Device number to prove it.
    query = dict(
        source_sha256=original.source_sha256,
        expected_instance=original.instance,
        new_instance=device[1],
    )
    plan = original.preview(**query)
    candidate, _ = original.export(**query, plan_sha256=plan["plan_sha256"])
    parameters = ParameterApplication(candidate, files[11], files[12])
    data, _ = parameters.compile()
    matched = {
        p["property"]
        for p in parameters.parameters
        if p["class"] == 194 and p["instance"] == device[1]
    }
    required = {75, 70, 4128, 4129}
    if summary["name"] != identity.get("object-name"):
        required.add(2390)
    result = MoiIdentity(data).summary()
    if (
        not required <= matched
        or result["instance"] != device[1]
        or result["name"] != identity.get("object-name")
        or result["model"] != identity["model-name"]
        or result["format_versions"] != summary["format_versions"]
    ):
        raise ValueError(
            "Saved root identifier, name, model or format differs from the captured controller."
        )
    return data
