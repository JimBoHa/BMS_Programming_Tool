"""Source-pinned local I/O copies, including saved-effective factory identities.

No field authority is created by this compiler. A separate transfer service must
bind the original capture, actual identity, interface, fresh settings and review.
"""

import math
from typing import Literal

from bacpypes3.pdu import PDUData
from bacpypes3.primitivedata import (
    ObjectIdentifier,
    TagClass,
    TagList,
)
from pydantic import Field, model_validator

from .hardware_survey import model_capacity
from .models import StrictModel
from .moi_identity import MoiIdentity, controller_name, seal, sha
from .moi_parameters import ParameterApplication
from .native_contact_points import CONTACT_ACTIONS, compile_contact
from .native_inputs import archive, check_direct_allocation, raw_property, record_instance
from .native_output_points import (
    ALLOCATION_ACTIONS,
    OUTPUT_ACTIONS,
    OUTPUT_MODES,
    TERMINALS,
    compile_output,
)
from .native_parameter_qualification import qualify_parameter_additions

PROFILE = "native-saved-effective-local-io/1"
FORMATS = {(66, 65)}
FACTORY_FORMAT = {"acs": 67, "dmcs": 65}
DIRECT_FORMAT = {"acs": 68, "dmcs": 65}


def direct_cv_application(identity):
    """This release loads its application without the older preset selector."""
    return (
        identity.get("firmware-revision") == "12.0.2.11"
        and identity.get("model-name") == "M4-CVM03050-0"
        and identity.get("vendor-identifier") == 5
    )


def matching_direct_source(summary, identity):
    return (
        direct_cv_application(identity)
        and summary.get("format_versions") == DIRECT_FORMAT
        and summary.get("model") == identity["model-name"]
        and summary.get("root_class") == 194
        and summary.get("root_ref") == "8-1"
        and summary.get("name") == identity.get("object-name")
        and identity.get("device") == f"device,{summary.get('instance')}"
    )


# Firmware, application release and ACS/DMCS are separate version spaces.
# A matching pair permits offline review only. Never infer bank support from it.
RETAINED_CV_VERSIONS = {
    "10.0.0.2125": (66, 65),
    "10.0.2.11": (66, 65),
    "11.0.2.8": (67, 65),
}
CV_MODELS = {
    "M4-CVM03050-0",
    "M4-CVM03050-0P",
    "M4-CVE03050-0P",
    "F4-CVM03050-0",
    "F4-CVM03050-0P",
    "F4-CVE03050-0P",
}


def factory_io_candidate(summary, identity):
    """Identify a retained factory capture worth inspecting, without granting write authority."""
    versions = summary.get("format_versions", {})
    if (
        summary.get("instance") != 1
        or summary.get("root_class") != 194
        or summary.get("root_ref") != "8-1"
        or identity.get("vendor-identifier") != 5
        or summary.get("model") not in CV_MODELS
        or summary.get("model") != identity.get("model-name")
    ):
        return False
    return (versions.get("acs"), versions.get("dmcs")) in FORMATS or (
        versions == FACTORY_FORMAT
        and identity.get("model-name") == "M4-CVM03050-0"
        and identity.get("firmware-revision") == "11.0.2.8"
    )


def retained_cv_identity(summary, identity):
    versions = summary.get("format_versions") or {}
    return (
        identity.get("vendor-identifier") == 5
        and identity.get("model-name") == summary.get("model") == "M4-CVM03050-0"
        and summary.get("root_class") == 194
        and summary.get("root_ref") == "8-1"
        and RETAINED_CV_VERSIONS.get(identity.get("firmware-revision"))
        == (versions.get("acs"), versions.get("dmcs"))
        and (summary.get("instance") == 1 or summary.get("name") == identity.get("object-name"))
    )


def reassigned_io_candidate(summary, identity):
    previous = summary.get("instance")
    return (
        type(previous) is int
        and 1 < previous <= 4194302
        and isinstance(identity.get("object-name"), str)
        and bool(identity["object-name"].strip())
        and identity.get("device") != f"device,{previous}"
        and retained_cv_identity(summary, identity)
    )


def uses_saved_device_number(proof):
    return proof["original_identity"]["instance"] != proof["effective_identity"]["instance"]


def effective_source(files, identity, *, retained_copy=False, reassigned_io=False):
    if set(files) != {3, 11, 12} or identity.get("vendor-identifier") != 5:
        raise ValueError("A complete native capture and exact native-family identity are required.")
    original = MoiIdentity(files[3])
    summary = original.summary()
    versions = summary["format_versions"]
    device = ObjectIdentifier(identity["device"])
    if int(device[0]) != 8 or not 1 <= device[1] <= 4194302:
        raise ValueError("Use an actual responding Device identity.")
    source = files[3]
    factory = original.instance != device[1]
    if direct_cv_application(identity) and not (
        retained_copy and matching_direct_source(summary, identity)
    ):
        raise ValueError(
            "Direct CV I/O requires a matched capture with the original identity and format."
        )
    retained = (
        matching_direct_source(summary, identity)
        or (
            retained_copy
            and (factory or versions == FACTORY_FORMAT)
            and retained_cv_identity(summary, identity)
        )
        or (factory and reassigned_io and reassigned_io_candidate(summary, identity))
    )
    if (versions["acs"], versions["dmcs"]) not in FORMATS and not (
        retained or (factory and factory_io_candidate(summary, identity))
    ):
        raise ValueError("Saved-effective I/O requires a separately qualified format pair.")
    if factory:
        if not retained and (
            original.instance != 1 or original.ref != "8-1" or original.root["class_id"] != 194
        ):
            raise ValueError("An unmatched native root is not a qualified factory identity.")
        query = dict(
            source_sha256=original.source_sha256,
            expected_instance=original.instance,
            new_instance=device[1],
        )
        review = original.preview(**query)
        source, _ = original.export(**query, plan_sha256=review["plan_sha256"])
    parameters = ParameterApplication(source, files[11], files[12])
    output, merge = parameters.compile()
    actual = MoiIdentity(output)
    matched = {(r["class"], r["instance"], r["property"]) for r in parameters.parameters}
    required = {75, 70, 2390}
    if retained and summary["name"] == identity["object-name"]:
        required.remove(2390)  # Unchanged names can be stored solely in the native root.
    if factory and not {(194, device[1], prop) for prop in required} <= matched:
        raise ValueError("Factory identity requires saved Device identifier, name and model.")
    if (retained or versions == FACTORY_FORMAT) and not {
        (194, device[1], 4128),
        (194, device[1], 4129),
    } <= matched:
        raise ValueError("The factory capture must also retain both assigned format versions.")
    if (
        actual.instance != device[1]
        or actual.summary()["name"] != identity["object-name"]
        or actual.summary()["model"] != identity["model-name"]
        or actual.summary()["format_versions"] != versions
    ):
        raise ValueError("Saved-effective source differs from the independently read identity.")
    qualified = qualify_parameter_additions(output, merge)
    return actual, {
        "profile": PROFILE,
        "original_file_sha256": {str(k): sha(v) for k, v in files.items()},
        "original_identity": summary,
        "effective_identity": actual.summary(),
        "factory_identity_materialized": factory and original.instance == 1,
        "saved_parameter_merge": merge,
        "parameter_type_qualification": qualified,
        "controller_queries": False,
        "controller_writes": False,
    }


class RuntimeIOEdit(StrictModel):
    action: str
    object_instance: int = Field(ge=1, le=4194302, strict=True)
    slot: int = Field(ge=1, le=5, strict=True)
    name: str | None = None
    description: str = Field(default="", max_length=128)
    expected_slot: int | None = Field(default=None, ge=1, le=5, strict=True)
    polarity: Literal["normal", "reverse"] | None = None
    template_instance: int | None = Field(default=None, ge=1, le=4194302, strict=True)

    @model_validator(mode="after")
    def shape(self):
        if self.description:
            controller_name(self.description)
        if self.polarity is not None and self.action not in (
            "allocate-binary",
            "binary-input-polarity",
        ):
            raise ValueError("Only contact allocation and polarity edits accept a polarity.")
        if self.action not in ALLOCATION_ACTIONS and self.template_instance is not None:
            raise ValueError("Only a new output takes a source template.")
        if self.action not in OUTPUT_ACTIONS and self.slot > 3:
            raise ValueError("Select one of the three supported input or binary terminals.")
        if self.action == "allocate-discrete-output":
            if (
                self.name is None
                or self.slot > 3
                or self.expected_slot is not None
                or self.template_instance is not None
            ):
                raise ValueError(
                    "Use a new named two-state point on an internally powered binary terminal."
                )
            controller_name(self.name)
            return self
        if self.action in OUTPUT_ACTIONS:
            mode = OUTPUT_MODES[self.action]
            if self.slot not in TERMINALS[mode] or self.expected_slot in (None, self.slot):
                raise ValueError(
                    "Select a source and a different terminal compatible with its signal."
                )
            if self.action in ALLOCATION_ACTIONS:
                if self.name is None or self.template_instance in (None, self.object_instance):
                    raise ValueError(
                        "A new output requires a name, unused instance and separate source point."
                    )
                controller_name(self.name)
            elif self.name is not None or self.description:
                raise ValueError("A terminal move preserves the point name and description.")
            return self
        if self.action == "allocate-binary":
            if self.name is None or self.expected_slot is not None:
                raise ValueError("Binary allocation requires a new name and no old slot.")
            controller_name(self.name)
        elif self.action in CONTACT_ACTIONS:
            if self.name is not None or self.description or self.expected_slot is None:
                raise ValueError(
                    "Select an existing contact and preserve its name and description."
                )
            if self.action == "binary-input-terminal" and self.expected_slot == self.slot:
                raise ValueError("Choose a different contact terminal.")
            if self.action == "binary-input-polarity" and (
                self.polarity is None or self.expected_slot != self.slot
            ):
                raise ValueError("A polarity edit requires a polarity and the same terminal.")
        else:
            raise ValueError("Select a supported local input or output edit.")
        return self


def configuration_guard(app):
    """Bind every effective field except separately documented runtime outputs."""
    rows = []
    for r in app.records:
        props = []
        public = app.reader.scalar(r, 75)
        binary = isinstance(public, str) and int(ObjectIdentifier(public)[0]) in (3, 4, 5)
        for pid, p in sorted(r["properties"].items()):
            value = app.reader.scalar(r, pid)
            if r["class_id"] == 570 and pid == 3506:
                if not isinstance(value, float) or not math.isfinite(value):
                    raise ValueError("Calculated airflow offset has no finite Real type.")
                continue
            if binary and pid in (15, 33):
                if type(value) is not int or not 0 <= value <= 4294967295:
                    raise ValueError("Runtime binary counter has no Unsigned32 type.")
                continue
            props.append((pid, app.data[p["value_start_offset"] : p["value_end_offset"]].hex()))
        rows.append((r["class_id"], app.data[r["offset"] + 6 : r["offset"] + 10].hex(), props))
    return seal({"header": app.data[:14].hex(), "records": rows})


def _network_only_sa(app, row):
    """Admit explicit mapped network values, never physical SA I/O maps."""
    prop = row["properties"].get(1248)
    if prop is None:
        raise ValueError("An SA device has no qualified mapped-value declaration.")
    raw = app.data[prop["value_start_offset"] : prop["value_end_offset"]]
    if raw[-1:] != b"\x2f":
        raise ValueError("Unclosed SA mapped-value declaration.")
    tags = TagList.decode(PDUData(raw[:-1]))
    stack, mapped, first = [], set(), False
    for tag in tags:
        if tag.tag_class == TagClass.opening:
            if not stack:
                if tag.tag_number != 3:
                    raise ValueError("Unknown SA mapped-value group.")
                first = True
            stack.append(tag.tag_number)
        elif tag.tag_class == TagClass.closing:
            if not stack or stack.pop() != tag.tag_number or first:
                raise ValueError("Invalid SA mapped-value framing.")
        elif not stack:
            raise ValueError("Unexpected SA mapped-value content.")
        elif first:
            if len(stack) != 1 or tag.tag_class != TagClass.application or tag.tag_number != 12:
                raise ValueError("SA mapping lacks an explicit local Object Identifier.")
            obj = tag.app_to_object()
            if int(obj[0]) not in (2, 5, 19, 40) or str(obj) in mapped:
                raise ValueError("Physical/duplicate SA mappings require another host profile.")
            if sum(app.reader.scalar(r, 75) == str(obj) for r in app.records) != 1:
                raise ValueError("SA mapped value has no unique native owner.")
            mapped.add(str(obj))
            first = False
        elif len(stack) == 1 and tag.tag_class == TagClass.application and tag.tag_number == 12:
            raise ValueError("Ambiguous local SA mapping identifier.")
        if len(stack) > 8 or len(mapped) > 64:
            raise ValueError("SA mapped-value declaration exceeds this profile.")
    if stack or not mapped:
        raise ValueError("Incomplete SA mapped-value declaration.")
    return {"declaration_sha256": sha(raw), "mapped_network_values": sorted(mapped)}


def qualified_io_source(files, identity, *, retained_copy=False):
    app, proof = effective_source(files, identity, reassigned_io=True, retained_copy=retained_copy)
    capacity, sa_proof = local_io_host(app, identity)
    return app, proof, capacity, sa_proof


def local_io_host(app, identity):
    """Check the physical host independently of how its application was obtained."""
    capacity = model_capacity(identity["model-name"])
    if capacity is None or identity["model-name"] not in CV_MODELS:
        raise ValueError(
            "This local I/O profile requires separately documented CV terminal capacity."
        )
    if any(r["class_id"] in (598, 243, 671, 673) for r in app.records):
        raise ValueError(
            "Configured expansion modules require a separately qualified host profile."
        )
    sa_proof = [_network_only_sa(app, r) for r in app.records if r["class_id"] == 910]
    for r in app.records:
        if r["class_id"] in (240, 242, 239, 241, 251) and (
            2577 in r["properties"] or app.reader.scalar(r, 3645) not in (None, 0)
        ):
            raise ValueError("A physical I/O device reference needs another host profile.")
    return capacity, sa_proof


def _saved_hardware_period(original, old, effective, row):
    before = original.reader.scalar(old, 3545)
    after = effective.reader.scalar(row, 3545)
    return (
        (raw_property(original, old, 3545) or b"")[:1] == b"\x44"
        and (raw_property(effective, row, 3545) or b"")[:1] == b"\x44"
        and before == -1.0
        and isinstance(after, float)
        and math.isfinite(after)
        and after > 0
    )


def direct_io_image(files, effective, *, restore_periods=False):
    """Retain the original representation of the SA setup and empty text.

    Only a saved-only true Setup on a typed SA device, or identical empty
    text with another encoding, may use the original record. Replaying the
    source slots against the edited image must reconstruct every byte.
    Exact rollback can additionally retain a hardware period sentinel if
    the saved positive Real is checked before transfer and on readback.
    """
    original = MoiIdentity(files[3])
    classes = (575, 910, 252) if restore_periods else (575, 910)
    source = {
        (r["class_id"], record_instance(original, r)): r
        for r in original.records
        if r["class_id"] in classes
    }
    rows, restored = [], []
    for row in effective.records:
        raw = effective.data[row["offset"] : row["end_offset"]]
        cid = row["class_id"]
        if cid in classes:
            instance = record_instance(effective, row)
            old = source[(cid, instance)]
            pid = {910: 518, 575: 2305, 252: 3545}[cid]
            if (
                (
                    cid == 910
                    and pid not in old["properties"]
                    and effective.reader.scalar(row, pid) is True
                )
                or (cid == 252 and _saved_hardware_period(original, old, effective, row))
                or (
                    cid == 575
                    and original.reader.scalar(old, pid) == effective.reader.scalar(row, pid) == ""
                )
            ):
                previous = original.data[old["offset"] : old["end_offset"]]
                if previous != raw:
                    raw = previous
                    restored.append({"class": cid, "instance": instance, "property": pid})
        rows.append(raw)
    if not restored:
        return effective.source, []
    output = archive(effective, rows)
    replay, merge = ParameterApplication(output, files[11], files[12]).compile()
    qualify_parameter_additions(replay, merge)
    if MoiIdentity(replay).data != effective.data or sorted(
        (v["class"], v["instance"], v["property"]) for v in merge["changed_parameters"]
    ) != sorted((v["class"], v["instance"], v["property"]) for v in restored):
        raise ValueError("The direct CV image would omit a saved configuration change.")
    return output, restored


def compile_io(files, identity, edit, *, matched_capture=False):
    edit = RuntimeIOEdit.model_validate(edit)
    app, proof, capacity, sa_proof = qualified_io_source(
        files, identity, retained_copy=matched_capture
    )
    output, report = _edit_copy(files, app, proof, capacity, sa_proof, edit)
    if direct_cv_application(identity):
        effective = MoiIdentity(output)
        output, saved_only = direct_io_image(files, effective)
        report.update(
            saved_only_fields=saved_only,
            expected_effective_sha256=sha(effective.data),
            output_sha256=sha(output),
            native_output_sha256=sha(MoiIdentity(output).data),
        )
    return output, report


def _edit_copy(files, app, proof, capacity, sa_proof, edit, *, replacement_review=False):
    if edit.action in OUTPUT_ACTIONS:
        new, replaced, change = compile_output(app, edit)
    else:
        new, replaced, change = compile_contact(
            app, capacity, edit, replacement_review=replacement_review
        )
    oid, changes = change["object"], [change]
    records = [
        new if r is replaced else app.data[r["offset"] : r["end_offset"]] for r in app.records
    ]
    inserted = None
    if replaced is None:
        # Preserve the final root drawing table. On direct CV applications the
        # physical points also precede the root control sequence.
        inserted = len(records)
        last = app.records[-1]
        if last["class_id"] == 127 and {3383, 3384} <= last["properties"].keys():
            inserted -= 1
        if app.summary()["format_versions"] == DIRECT_FORMAT:
            check_direct_allocation(app, edit.object_instance)
            sequences = [j for j, row in enumerate(app.records) if row["class_id"] == 575]
            if len(sequences) > 1:
                raise ValueError("The direct CV application has an ambiguous root sequence.")
            if sequences:
                inserted = min(inserted, sequences[0])
        records.insert(inserted, new)
    output = archive(app, records)
    checked = MoiIdentity(output)
    expected_count = len(app.records) + (replaced is None)
    if len(checked.records) != expected_count or checked.instance != app.instance:
        raise ValueError("Compiled I/O copy changed unrelated membership or Device identity.")
    unchanged = list(checked.records)
    if inserted is not None:
        added = unchanged.pop(inserted)
        if checked.reader.scalar(added, 75) != oid:
            raise ValueError("The inserted point has the wrong identity.")
    for before, after in zip(app.records, unchanged, strict=True):
        if before is replaced:
            continue
        if (
            app.data[before["offset"] : before["end_offset"]]
            != checked.data[after["offset"] : after["end_offset"]]
        ):
            raise ValueError("An unrelated native record changed during I/O compilation.")
    if replaced is not None and edit.action in CONTACT_ACTIONS:
        # Some controllers save these properties separately from their application.
        remapped, _ = ParameterApplication(output, files[11], files[12]).compile()
        replay = MoiIdentity(remapped)
        ref = app.reader.scalar(replaced, 32527)
        intended, effective = checked.reader.records[ref], replay.reader.records[ref]
        for pid in (31, 519, 84):
            if checked.reader.scalar(intended, pid) != replay.reader.scalar(effective, pid):
                raise ValueError(
                    "Saved parameters would reinstate the previous contact configuration."
                )
    return output, {
        **proof,
        "edit": edit.model_dump(
            exclude={key for key in ("template_instance", "polarity") if getattr(edit, key) is None}
        ),
        "changes": changes,
        "effective_source_sha256": app.source_sha256,
        "configuration_guard": configuration_guard(app),
        "output_sha256": sha(output),
        "native_output_sha256": sha(checked.data),
        "object_id": oid,
        "object_name": edit.name if replaced is None else app.reader.scalar(replaced, 2390),
        "all_other_effective_records_preserved": True,
        "graph_wires_changed": False,
        "original_record_count": len(app.records),
        "output_record_count": len(checked.records),
        "hardware_reference": capacity["source"],
        "network_only_sa_devices": sa_proof,
    }
