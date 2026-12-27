"""Field transfers need an application type, not merely a valid PSS storage type."""

import math

from bacpypes3.pdu import PDUData
from bacpypes3.primitivedata import ObjectIdentifier, TagClass, TagList

from .moi_identity import MoiIdentity, sha

PROFILE = "native-omitted-application-field-types/1"
# Native format-family attributes, independently qualified against their
# application definitions. These do not select models, objects or inventories.
MODULE_TYPES = {
    (240, 1302): 1,  # hardware input presence Boolean
    (252, 3413): 1,
    (252, 3414): 4,
    (252, 3415): 4,
    (252, 3545): 4,
    (252, 64587): 2,
    (570, 3506): 4,  # calculated flow calibration Real
    (575, 2305): 7,  # control-sequence database identifier string
}
ROOT_TYPES = {32583: 9, 119: 3, 1017: 3, 1093: 3, 988: "five-unsigned", 1040: "five-unsigned"}
# The input profile declares these application/data-model pairs. Do not infer
# an omitted-field schema for an unqualified release, even from valid PSS bytes.
ANALOG_DEFAULT_FORMATS = {(60, 60), (62, 62), (66, 65)}
ANALOG_DEFAULT_TYPES = {
    (240, 813): "unsigned-byte",  # AI calculation default, not an Enum or Boolean
    (240, 3164): 4,  # AI filter Time Constant (Real seconds)
}
# Each field has a release definition and an independent typed application
# or device-property observation. PSS storage alone does not admit a field.
RELEASE_FIELD_TYPES = {
    (60, 60): {
        (241, 652): 4,
        (241, 653): 4,
        (526, 28): 7,
        (527, 28): 7,
        (528, 28): 7,
        (530, 28): 7,
    },
    (66, 65): {(910, 518): 1, (628, 1302): 1},
    (62, 62): {
        (241, 652): 4,
        (241, 653): 4,
        (251, 84): "polarity",
        (526, 3113): 4,
        (526, 28): 7,
        (527, 28): 7,
        (529, 28): 7,
        (530, 28): 7,
    },
}


def qualify_parameter_additions(application, parameter_merge):
    if parameter_merge.get("box_flow_results"):
        raise ValueError(
            "Historical box flow test results are available in this capture. "
            "Their preservation during a field transfer has not been verified."
        )
    return inspect_added_types(application, parameter_merge)


def inspect_added_types(application, parameter_merge):
    """Check native field types independently of any transfer or history decision."""
    added = [row for row in parameter_merge["changed_parameters"] if row.get("added")]
    if not added:
        return {"profile": PROFILE, "qualified_fields": 0, "model_inventory_used": False}
    paired = {
        (r["class"], r["instance"], r["property"]): r
        for r in parameter_merge.get("retained_runtime_parameters", [])
        if r.get("active_value_sha256")
    }
    app = MoiIdentity(application)
    objects = {
        int.from_bytes(app.data[r["offset"] + 6 : r["offset"] + 10], "big"): r for r in app.records
    }
    if len(objects) != len(app.records):
        raise ValueError("Ambiguous native objects prevent omitted-field type qualification.")
    changed_state_definitions = {
        (row["class"], row["instance"])
        for row in parameter_merge["changed_parameters"]
        if row["property"] in (74, 75, 931)
    }
    for field in added:
        cid, instance, pid = field["class"], field["instance"], field["property"]
        record = objects.get(cid << 22 | instance)
        if record is None:
            raise ValueError("An omitted saved field no longer has its original native object.")
        expected = ROOT_TYPES.get(pid) if record is app.root else MODULE_TYPES.get((cid, pid))
        versions = app.summary()["format_versions"]
        version = (versions["acs"], versions["dmcs"])
        expected = RELEASE_FIELD_TYPES.get(version, {}).get((cid, pid), expected)
        if versions == {"acs": 62, "dmcs": 62} and (cid, pid) in {
            (241, 65),  # Analog Output Max Pres Value
            (241, 69),  # Analog Output Min Pres Value
            (241, 3930),  # Analog Output Use COV Min Send Time
            (251, 104),  # Position Adjust Output Relinquish Default
            (628, 3930),  # Analog Input Use COV Min Send Time
        }:
            declared = app.reader.scalar(record, 75)
            input_object = cid == 628
            if (
                not isinstance(declared, str)
                or (record["properties"].get(75, {}).get("scalar") or {}).get("datatype")
                != "ObjectIdentifier"
                or int(ObjectIdentifier(declared)[0]) != (0 if input_object else 1)
            ):
                label = "Analog Input" if input_object else "Analog Output"
                raise ValueError(f"The saved configuration has no declared native {label}.")
            value = app.reader.scalar(record, pid)
            if pid in (65, 69, 104):
                if type(value) is not float or not math.isfinite(value):
                    raise ValueError(
                        "Saved output limit or default must be a finite application Real."
                    )
                expected = 4
            else:
                if type(value) is not bool:
                    raise ValueError("Saved COV timing selection must be a Boolean.")
                expected = 1
        if record is app.root and (cid, pid) == (194, 58) and versions == {"acs": 62, "dmcs": 62}:
            if any(
                (row["class"], row["instance"]) == (cid, instance)
                and row["property"] in (75, 4128, 4129)
                for row in parameter_merge["changed_parameters"]
            ):
                raise ValueError("A changed Device identity or format cannot qualify its Location.")
            if not isinstance(app.reader.scalar(record, pid), str):
                raise ValueError("Saved Device Location must be one application CharacterString.")
            expected = 7
        if version in ANALOG_DEFAULT_FORMATS:
            expected = ANALOG_DEFAULT_TYPES.get((cid, pid), expected)
        if (cid, pid) == (251, 978) and app.summary()["format_versions"] == {"acs": 60, "dmcs": 60}:
            # The native 6.0 application definition declares this actuator
            # field as an application-persistent UnsignedLong. Later schemas
            # remove it; do not generalize it to another data-model release.
            expected = 2
        if (cid, pid) == (524, 3111) and (versions["acs"], versions["dmcs"]) in {
            (60, 60),
            (62, 62),
        }:
            # Default Occupancy uses the four-state effective-occupancy enumeration.
            # The schedule and override inputs have separate enumerations.
            value = app.reader.scalar(record, pid)
            if type(value) is not int or value not in range(4):
                raise ValueError("Saved Default Occupancy is outside its four-state enumeration.")
            expected = 9  # BACnet application Enumerated
        if version == (60, 60) and (cid, pid) == (612, 30033):
            # Saved Test Status is an Enumerated on this version of the box test
            # object. Only recognize it alongside the two matching historical
            # fields for local inspection. A transfer still rejects that history.
            history = parameter_merge.get("box_flow_results", [])
            if (
                {r["property"] for r in history if r["class"] == cid and r["instance"] == instance}
                == {3668, 3669}
                and app.reader.scalar(record, 75) == f"612,{instance}"
                and app.reader.scalar(record, pid) in (2, 3)
            ):
                expected = 9
        if expected is None and pid in (15, 33):
            declared = app.reader.scalar(record, 75)
            if isinstance(declared, str) and int(ObjectIdentifier(declared)[0]) in (3, 4, 5):
                expected = 2
        if (cid, pid) in {(141, 104), (529, 3113)} and versions == {"acs": 62, "dmcs": 62}:
            # These multistate defaults select their enum from the native object's
            # Number of States and Enum Set. Only the four-state occupancy set
            # has been qualified for reconstruction under this release.
            props = record["properties"]
            oid = app.reader.scalar(record, 75)
            if (
                (cid, instance) in changed_state_definitions
                or not isinstance(oid, str)
                or (props.get(75, {}).get("scalar") or {}).get("datatype") != "ObjectIdentifier"
                or int(ObjectIdentifier(oid)[0]) != 19
                or props.get(74, {}).get("scalar") != {"datatype": "Unsigned", "value": 4}
                or props.get(931, {}).get("scalar") != {"datatype": "Enumerated", "value": 345}
            ):
                raise ValueError("Unqualified native multistate default definition.")
            value = app.reader.scalar(record, pid)
            if type(value) is not int or value not in range(4):
                raise ValueError("Saved multistate occupancy default is outside its enumeration.")
            expected = 9  # BACnet application Enumerated
        history = paired.get((cid, instance, pid))
        if (cid, pid) == (528, 28) and versions == {"acs": 62, "dmcs": 62}:
            if any(
                (r["class"], r["instance"]) == (app.root["class_id"], app.instance)
                and r["property"] in (4128, 4129)
                for r in parameter_merge["changed_parameters"]
            ):
                raise ValueError(
                    "A saved format change cannot qualify a Multi-state Value description."
                )
            oid = record["properties"].get(75, {}).get("scalar") or {}
            if (
                oid.get("datatype") != "ObjectIdentifier"
                or oid.get("value") != f"multi-state-value,{instance}"
            ):
                raise ValueError("Saved description has no matching Multi-state Value.")
            if not isinstance(app.reader.scalar(record, pid), str):
                raise ValueError(
                    "A saved Multi-state Value description must be a character string."
                )
            expected = 7
        if history and versions == {"acs": 62, "dmcs": 62}:
            if (cid, pid) in {(526, 28), (527, 28)} and history[
                "role"
            ] == "superseded-inline-description":
                expected = 7
            if (cid, pid) == (251, 721) and history["role"] == "superseded-output-restore-mask":
                expected = 8
        if expected is None:
            raise ValueError(
                f"Unqualified omitted application property {cid}:{pid}. Its storage type alone does not establish a transferable application type. Original files are retained."
            )
        prop = record["properties"][pid]
        raw = app.data[prop["value_start_offset"] : prop["value_end_offset"]]
        if history and sha(raw) != history["active_value_sha256"]:
            raise ValueError("Reconstructed value differs from the verified active saved record.")
        if raw[-1:] != b"\x2f":
            raise ValueError("Omitted application property has an unclosed value.")
        tags = list(TagList.decode(PDUData(raw[:-1])))
        if expected == "polarity":
            if not (
                len(tags) == 1
                and tags[0].tag_class == TagClass.application
                and tags[0].tag_number == 9
                and tags[0].tag_data in (b"\x00", b"\x01")
            ):
                raise ValueError(
                    "Omitted actuator polarity must be a normal or reverse application Enumerated."
                )
            continue
        valid = (
            (
                len(tags) == 1
                and tags[0].tag_class == TagClass.application
                and tags[0].tag_number == 2
                and len(tags[0].tag_data) == 1
            )
            if expected == "unsigned-byte"
            else (
                len(tags) == 5
                and all(
                    t.tag_class == TagClass.application
                    and t.tag_number == 2
                    and len(t.tag_data) == 1
                    for t in tags
                )
            )
            if expected == "five-unsigned"
            else (
                len(tags) == 1
                and tags[0].tag_class == TagClass.application
                and tags[0].tag_number == expected
            )
        )
        if not valid:
            raise ValueError(
                f"Omitted saved property {cid}:{pid} does not match its qualified application datatype."
            )
    return {"profile": PROFILE, "qualified_fields": len(added), "model_inventory_used": False}
