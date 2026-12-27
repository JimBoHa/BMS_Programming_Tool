"""Read input assignments separately from proof that a parallel reheat drawing can use them."""

from .moi_identity import MoiIdentity, sha
from .moi_parameters import ParameterApplication
from .native_inline_monitor import MODELS, single
from .native_inputs import NativeInputInventory, record_instance
from .native_io_records import scalar_bytes
from .native_parallel_reheat import topology, zone_floating_60


def _inputs(source):
    app = source.app
    read = app.reader.scalar
    capacity = source.hardware["capacity"]["universal_inputs"]
    local = {}
    network = []
    for row in app.records:
        cid = row["class_id"]
        obj = read(row, 75)
        if cid not in (240, 242, 628):
            if (isinstance(obj, str) and obj.startswith(("analog-input,", "binary-input,"))) or (
                519 in row["properties"] and cid not in (239, 241, 251)
            ):
                raise ValueError("An unknown input record prevents a reliable terminal inventory.")
            continue
        for field, kind in [
            (75, "ObjectIdentifier"),
            (31, "CharacterString"),
            (2390, "CharacterString"),
            (32527, "CharacterString"),
        ]:
            scalar_bytes(app, row, field, kind)
        label = read(row, 31)
        point = {"name": read(row, 2390), "object": obj, "terminal": label}
        kind = "binary-input" if cid == 242 else "analog-input"
        instance = record_instance(app, row)
        if obj != f"{kind},{instance}":
            raise ValueError("An input identifier differs from the native record.")
        if cid == 628:
            if label != "NetSensor" or 519 in row["properties"]:
                raise ValueError("Unrecognized network sensor assignment.")
            network.append(point)
            continue
        native_type = 3 if cid == 242 else 0
        if (
            read(row, 3645) not in (None, 0)
            or read(row, 32527) != f"{app.ref}/{native_type}_{instance}"
        ):
            raise ValueError("The input is not bound directly to this controller.")
        scalar_bytes(app, row, 519, "Unsigned")
        slot = read(row, 519)
        if (cid, label, slot, read(row, 518)) == (240, "AI1-Int", 4, 9):
            key = "integral"
        elif slot in capacity and source.occupied.get(slot) == obj and label == f"UI IN{slot}":
            key = f"IN{slot}"
        else:
            raise ValueError("An input terminal label does not match its physical assignment.")
        if key in local:
            raise ValueError("More than one input claims the same terminal.")
        if cid == 242:
            for prop in (4, 46):
                scalar_bytes(app, row, prop, "CharacterString")
            if 84 in row["properties"]:
                scalar_bytes(app, row, 84, "Enumerated")
                if read(row, 84) not in (0, 1):
                    raise ValueError("Unrecognized contact polarity.")
            point.update(
                active_text=read(row, 4),
                inactive_text=read(row, 46),
                polarity={None: None, 0: "normal", 1: "reverse"}[read(row, 84)],
            )
        local[key] = point
    if {key for key in local if key != "integral"} != {f"IN{i}" for i in source.occupied}:
        raise ValueError("A terminal owner could not be matched to a physical input.")
    return local, network


def inspect_inputs(files, *, variable_speed=False, zone_state=False, master_instance=None):
    """Inventory the saved application and run the selected topology check without an allocator."""
    if set(files) != {3, 11, 12}:
        raise ValueError("Inspect the application and both saved-parameter files together.")
    if (
        type(zone_state) is not bool
        or type(variable_speed) is not bool
        or sum((zone_state, variable_speed, master_instance is not None)) > 1
    ):
        raise ValueError("Select one parallel fan profile.")
    capture = ParameterApplication(files[3], files[11], files[12], read_box_flow=True)
    image, report = capture.compile(inspection_only=True)
    app = MoiIdentity(image)
    info = app.summary()
    versions = info["format_versions"]
    if (
        app.reader.errors
        or info["model"] not in MODELS
        or (versions["acs"], versions["dmcs"]) not in ((60, 60), (62, 62))
    ):
        raise ValueError("Fan input inspection requires a supported terminal capture.")
    if master_instance is not None and (
        type(master_instance) is not int
        or not 0 <= master_instance < 4194303
        or master_instance == app.instance
    ):
        raise ValueError("A follower needs a distinct, valid master instance.")
    source = NativeInputInventory(app)
    assignments, sensors = _inputs(source)
    root = single((r for r in app.records if r["class_id"] == 575), "Expected one root.")
    graph = app.reader.diagram(app.reader.scalar(root, 32527), retained_activity_refs=True)
    if app.reader.errors:
        raise ValueError("The native drawing contains errors.")
    contacts = [
        p
        for p in assignments.values()
        if p["object"].startswith("binary-input,") and p["name"] == "SF-S"
    ]
    reasons = []
    if not contacts:
        reasons.append("The saved application has no local binary input named SF-S.")
    elif len(contacts) > 1:
        reasons.append("There are multiple local SF-S inputs.")
    legacy = versions["acs"] == 60
    if legacy and (not zone_state or info["model"] != "FX-PCV1630-0"):
        reasons.append("Format 60 fan proof requires the FX zone-state floating profile.")
    channel = None
    if not reasons:
        try:
            points, _ = (
                zone_floating_60(app, graph)
                if legacy
                else topology(
                    app,
                    graph,
                    variable_speed=variable_speed,
                    zone_state=zone_state,
                    master_instance=master_instance,
                )
            )
        except ValueError as exc:
            reasons.append(str(exc))
        else:
            channel = app.reader.scalar(points["fan_status"], 75)
            if channel != contacts[0]["object"]:
                raise ValueError("The fan status path and terminal inventory disagree.")
    return {
        "profile": "native-parallel-input-inspection/1",
        "inputs_sha256": {str(n): sha(data) for n, data in files.items()},
        "effective_sha256": sha(app.data),
        "device_instance": app.instance,
        "controller_name": info["name"],
        "model": info["model"],
        "format_versions": versions,
        "selection": {
            "variable_speed": variable_speed,
            "zone_state": zone_state,
            "master_instance": master_instance,
        },
        "local_inputs": assignments,
        "network_inputs": sensors,
        "historical_box_flow_results": report.get("box_flow_results", []),
        "unassigned_in_capture": [
            f"IN{i}"
            for i in source.hardware["capacity"]["universal_inputs"]
            if i not in source.occupied
        ],
        "current_input_candidates": [p["object"] for p in contacts],
        "fan_path_matches": channel is not None,
        "fan_status_source": channel,
        "limitations": reasons,
        "field_check": "Verify the actual terminal and current switch, including fan start and stop. An unassigned terminal may be wired.",
        "physical_proof_verified": False,
        "production_transfer_qualified": False,
        "controller_queries": False,
        "writes": 0,
    }
