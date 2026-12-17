"""Assign a local CV template to the routed station described by a recorded inspection."""

import re
from xml.etree.ElementTree import SubElement

from .caf import Q
from .moi_identity import controller_name, seal
from .native_cv_values import uint
from .routed_discovery import _router


def _target(inspection):
    if not isinstance(inspection, dict):
        raise ValueError("Expected a CV inspection.")
    content = dict(inspection)
    digest = content.pop("inspection_sha256", None)
    if digest != seal(content) or content.get("profile") != "cv-background-inspection/1":
        raise ValueError("Inspection changed or belongs to another profile.")
    try:
        identity = content["identity"]
        target = content["target"]
        _router(target["router"])
        address = re.fullmatch(r"([1-9][0-9]{0,4}):([1-9][0-9]{0,2})", target["address"])
        instance = re.fullmatch(r"device,([0-9]{1,7})", identity["device"])
        if (
            not address
            or not instance
            or int(instance[1]) > 4194302
            or int(address[2]) > 127
            or int(address[1]) > 65534
            or int(address[1]) != target["dnet"]
            or identity["model-name"] != "M4-CVM03050-0"
            or identity["vendor-identifier"] != 5
            or not identity["firmware-revision"]
            or content["field_writes"] is not False
        ):
            raise ValueError("Expected an exact routed CV Device identity.")
        sizes = content["files"]
        for key in ("3", "13"):
            cap, used = sizes[key]["capacity"], sizes[key]["size"]
            if sizes[key]["type"] != ".moi" or type(sizes[key]["read_only"]) is not bool:
                raise ValueError("Expected an MOI file with recorded access mode.")
            if type(cap) is not int or type(used) is not int or not 0 <= used <= cap or not cap:
                raise ValueError("Invalid CV file capacity.")
        if (
            content["background_status"] != 0
            or content["system_status"] != 0
            or not sizes["3"]["size"]
        ):
            raise ValueError("Expected normal status and an active image.")
        return (
            int(instance[1]),
            controller_name(identity["object-name"]),
            int(address[1]),
            int(address[2]),
        )
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError("Incomplete CV inspection.") from exc


def _field(obj, pid, kind):
    prop = obj.find(f"{Q}property[@id='{pid}']")
    if prop is None or len(prop) != 1 or len(prop[0]) != 1 or prop[0][0].tag != Q + kind:
        raise ValueError(f"Missing or ambiguous CV template field {pid}.")
    return prop[0][0]


def _factory_bus(caf):
    # The base port class can describe either bus. Never pick the first
    # port or rely on editable labels to distinguish FC and SA.
    ports = [o for o in caf.objects.values() if o.get("classid") == "307"]
    try:
        if len(ports) == 2:
            fc, sa = sorted(ports, key=lambda o: o.get("objectid", ""))
            for obj, instance, role in ((fc, "1", "0"), (sa, "2", "1")):
                oid = _field(obj, 75, "BACoid")
                if (
                    obj.get("objectid") != instance
                    or oid.get("id") != "307"
                    or oid.text != instance
                    or _field(obj, 1180, "unsignedByte").text != role
                ):
                    break
            else:
                return fc
    except ValueError as exc:
        raise ValueError("Missing CV bus role or identity.") from exc
    raise ValueError("Ambiguous CV bus roles. Expected one FC and one SA port.")


def assign(caf, schema, inspection):
    """Modify only in-memory fields. Item references and SA bus addresses stay local."""
    instance, name, dnet, mac = _target(inspection)
    if inspection.get("format_versions") != schema.format_versions:
        raise ValueError("Inspection and release use different native formats.")
    device = caf.root[0]
    buses = [o for o in caf.objects.values() if o.get("classid") == "415"]
    roots = [o for o in caf.objects.values() if o.get("classid") == "575"]
    if len(buses) > 1 or len(roots) != 1:
        raise ValueError("Expected one FC Bus and one root control sequence.")
    bus = buses[0] if buses else _factory_bus(caf)
    device_name = _field(device, 2390, "string")
    application_name = _field(roots[0], 2390, "string")
    if device_name.text != application_name.text:
        raise ValueError("Template device and sequence names differ. Review them separately.")
    oid = _field(device, 75, "BACoid")
    # Converting a sensor in the editor can omit the default network.
    # Only the dedicated FC profile assigns the network from the inspection.
    if buses and bus.find(f"{Q}property[@id='875']") is None:
        prop = SubElement(bus, Q + "property", id="875")
        fc_network = SubElement(SubElement(prop, Q + "data"), Q + "unsignedShort")
    else:
        fc_network = _field(bus, 875, "unsignedShort")
    fc_station = _field(bus, 2858, "unsignedByte")
    prior = {
        "instance": oid.text,
        "name": device_name.text,
        "network": fc_network.text,
        "mac": fc_station.text,
    }
    device.set("objectid", str(instance))
    oid.text = str(instance)
    application_name.text = device_name.text = name
    # In base-class factory uploads the local FC network is independent
    # of the router DNET. Only the station follows the routed address.
    if buses:
        fc_network.text = str(dnet)
    network = uint(fc_network.text, 65534)
    if not network:
        raise ValueError("Expected a nonzero local FC network.")
    fc_station.text = str(mac)
    return {
        "inspection_sha256": inspection["inspection_sha256"],
        "template": prior,
        "image_fc_class": int(bus.get("classid")),
        "image_fc_network": network,
        "station": {"instance": instance, "name": name, "network": dnet, "mac": mac},
        "firmware": inspection["identity"]["firmware-revision"],
    }


def verify_assignment(app, assignment, inspection):
    station = assignment["station"]
    bus = [r for r in app.records if r["class_id"] == assignment["image_fc_class"]]
    if assignment["image_fc_class"] == 307:
        ports = {app.reader.scalar(r, 75): app.reader.scalar(r, 1180) for r in bus}
        if len(bus) != 2 or ports != {"307,1": 0, "307,2": 1}:
            raise ValueError("Reopened image lost the FC and SA bus roles.")
        bus = [r for r in bus if app.reader.scalar(r, 1180) == 0]
    root = [r for r in app.records if r["class_id"] == 575]
    if (
        len(bus) != 1
        or len(root) != 1
        or app.instance != station["instance"]
        or app.summary()["name"] != station["name"]
        or app.reader.scalar(root[0], 2390) != station["name"]
        or app.reader.scalar(bus[0], 875) != assignment["image_fc_network"]
        or app.reader.scalar(bus[0], 2858) != station["mac"]
    ):
        raise ValueError("Reopened CV image no longer matches the selected station.")
    sizes = inspection["files"]
    return {
        **assignment,
        "background_file": sizes["13"],
        "fits_reported_capacity": {
            fid: len(app.source) <= sizes[fid]["capacity"] for fid in ("3", "13")
        },
    }
