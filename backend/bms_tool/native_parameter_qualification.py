"""Field transfers need an application type, not merely a valid PSS storage type."""

from bacpypes3.pdu import PDUData
from bacpypes3.primitivedata import ObjectIdentifier, TagClass, TagList

from .moi_identity import MoiIdentity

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
    (67, 65): {(910, 518): 1},  # SA device Boolean, independently typed on this release.
    (62, 62): {
        (241, 652): 4,
        (251, 84): "polarity",
        (526, 3113): 4,
        (526, 28): 7,
        (527, 28): 7,
        (529, 28): 7,
        (530, 28): 7,
    },
}


def _occupancy_relinquish(app, record, instance, format_changed):
    """Check the native MSV enum definition, independent of saved storage."""

    # ACS 67 and 68 class 141 use Enum for property 104. Property 931 selects its set.
    # It is zero-based in the application even though the BACnet MSV is one-based.
    def tags(pid):
        prop = record["properties"].get(pid)
        if prop is None:
            return []
        raw = app.data[prop["value_start_offset"] : prop["value_end_offset"]]
        return list(TagList.decode(PDUData(raw[:-1]))) if raw.endswith(b"\x2f") else []

    state = tags(110)
    domain = tags(931)
    count = tags(74)
    value = tags(104)
    if (
        format_changed
        or app.reader.scalar(record, 75) != f"multi-state-value,{instance}"
        or len(domain) != 1
        or domain[0].tag_class != TagClass.application
        or domain[0].tag_number != 9
        or domain[0].tag_data != b"\x01\x59"
        or (
            74 in record["properties"]
            and (
                len(count) != 1
                or count[0].tag_class != TagClass.application
                or count[0].tag_number != 2
                or count[0].tag_data != b"\x04"
            )
        )
        or len(state) != 4
        or any(t.tag_class != TagClass.application or t.tag_number != 7 for t in state)
        or [str(t.app_to_object()).casefold() for t in state]
        != ["occupied", "unoccupied", "bypass", "standby"]
        or len(value) != 1
        or value[0].tag_class != TagClass.application
        or value[0].tag_number != 9
        or value[0].tag_data not in (b"\x00", b"\x01", b"\x02", b"\x03")
    ):
        raise ValueError("Saved MSV default requires the four-state native occupancy enumeration.")


def qualify_parameter_additions(application, parameter_merge):
    added = [row for row in parameter_merge["changed_parameters"] if row.get("added")]
    if not added:
        return {"profile": PROFILE, "qualified_fields": 0, "model_inventory_used": False}
    app = MoiIdentity(application)
    objects = {
        int.from_bytes(app.data[r["offset"] + 6 : r["offset"] + 10], "big"): r for r in app.records
    }
    if len(objects) != len(app.records):
        raise ValueError("Ambiguous native objects prevent omitted-field type qualification.")
    versions = app.summary()["format_versions"]
    version = (versions["acs"], versions["dmcs"])
    format_changed = any(
        row["class"] == app.root["class_id"]
        and row["instance"] == app.instance
        and row["property"] in (4128, 4129)
        for row in parameter_merge["changed_parameters"]
    )
    for field in added:
        cid, instance, pid = field["class"], field["instance"], field["property"]
        record = objects.get(cid << 22 | instance)
        if record is None:
            raise ValueError("An omitted saved field no longer has its original native object.")
        expected = ROOT_TYPES.get(pid) if record is app.root else MODULE_TYPES.get((cid, pid))
        if version == (67, 65) and (cid, pid) == (910, 518) and format_changed:
            raise ValueError("A saved format change cannot qualify an SA device Boolean.")
        expected = RELEASE_FIELD_TYPES.get(version, {}).get((cid, pid), expected)
        if version == (66, 65) and (cid, pid) == (251, 84):
            # Position Adjust Output declares enum set 3. A typed property read
            # confirms the native Normal/Reverse enumeration on this release.
            identity = record["properties"].get(75, {}).get("scalar")
            if format_changed or identity != {
                "datatype": "ObjectIdentifier",
                "value": f"analog-output,{instance}",
            }:
                raise ValueError("Saved actuator polarity requires its original analog output.")
            expected = "polarity"
        if version == (68, 65) and cid == 241 and pid in (652, 653):
            # The two output endpoints are independent Real percentages.
            # Reverse action is valid, so compare each to its domain only.
            identity = record["properties"].get(75, {}).get("scalar")
            if (
                format_changed
                or identity
                != {
                    "datatype": "ObjectIdentifier",
                    "value": f"analog-output,{instance}",
                }
                or any(
                    row["class"] == cid and row["instance"] == instance and row["property"] == 75
                    for row in parameter_merge["changed_parameters"]
                )
            ):
                raise ValueError("Saved scaling requires the original analog output and format.")
            value = app.reader.scalar(record, pid)
            if type(value) is not float or not 0 <= value <= 100:
                raise ValueError("Saved output scaling requires a Real percentage from 0 to 100.")
            expected = 4
        if version == (68, 65) and (cid, pid) == (910, 518):
            # Independent ReadProperty responses identify a class 910 device,
            # its Unsigned SA address and a Boolean flag. A saved slot cannot
            # establish its own type by changing the address or object identity.
            identity = record["properties"].get(75, {}).get("scalar")
            address = record["properties"].get(2858, {}).get("scalar")
            if (
                format_changed
                or identity != {"datatype": "ObjectIdentifier", "value": f"910,{instance}"}
                or not address
                or address["datatype"] != "Unsigned"
                or not 0 <= address["value"] <= 255
                or any(
                    row["class"] == cid
                    and row["instance"] == instance
                    and row["property"] in (75, 2858)
                    for row in parameter_merge["changed_parameters"]
                )
            ):
                raise ValueError(
                    "Unqualified omitted SA device Boolean requires its original format, "
                    "device identity and SA address."
                )
            expected = 1
        if version == (67, 65) and (cid, pid) == (598, 3590):
            # Class 598 declares an application-persistent UnsignedLong.
            # Preserve its captured value only on the original expansion object.
            if format_changed or app.reader.scalar(record, 75) != f"598,{instance}":
                raise ValueError("Expansion setting requires the original typed expansion object.")
            expected = 2
        if version in {(67, 65), (68, 65)} and (cid, pid) == (141, 104):
            _occupancy_relinquish(app, record, instance, format_changed)
            expected = 9
        if version in ANALOG_DEFAULT_FORMATS:
            expected = ANALOG_DEFAULT_TYPES.get((cid, pid), expected)
        if (cid, pid) == (251, 978) and app.summary()["format_versions"] == {"acs": 60, "dmcs": 60}:
            # The native 6.0 application definition declares this actuator
            # field as an application-persistent UnsignedLong. Later schemas
            # remove it; do not generalize it to another data-model release.
            expected = 2
        if (cid, pid) == (524, 3111) and version in {
            (60, 60),
            (62, 62),
            (66, 65),
            (67, 65),
        }:
            if versions["dmcs"] == 65 and format_changed:
                raise ValueError("A saved format change cannot qualify Default Occupancy.")
            # Default Occupancy uses the four-state effective-occupancy enumeration.
            # The schedule and override inputs have separate enumerations.
            value = app.reader.scalar(record, pid)
            if type(value) is not int or value not in range(4):
                raise ValueError("Saved Default Occupancy is outside its four-state enumeration.")
            expected = 9  # BACnet application Enumerated
        if expected is None and pid in (15, 33):
            declared = app.reader.scalar(record, 75)
            if isinstance(declared, str) and int(ObjectIdentifier(declared)[0]) in (3, 4, 5):
                expected = 2
        if expected is None:
            raise ValueError(
                f"Unqualified omitted application property {cid}:{pid}. Its storage type alone does not establish a transferable application type. Original files are retained."
            )
        prop = record["properties"][pid]
        raw = app.data[prop["value_start_offset"] : prop["value_end_offset"]]
        if raw[-1:] != b"\x2f":
            raise ValueError("Omitted application property has an unclosed value.")
        tags = list(TagList.decode(PDUData(raw[:-1])))
        if (cid, pid) == (598, 3590) and (len(tags) != 1 or not 1 <= len(tags[0].tag_data) <= 4):
            raise ValueError("An expansion setting requires one 32-bit Unsigned value.")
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
