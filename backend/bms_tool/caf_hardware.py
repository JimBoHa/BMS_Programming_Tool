"""Guarded offline relocation of existing local terminal bindings in observed CAFs.

Only two existing scalar leaves change. This is an archive edit, not native
compilation, a controller download, a cross-host relocation, or physical wiring.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re

from pydantic import Field

from .caf import CafArchive, Q
from .models import StrictModel

VMA_SOURCE = "https://docs.johnsoncontrols.com/bas/r/Metasys/en-US/VMA1615/1626/1628/1630-VAV-Controllers-Installation-Guide/K/Technical-specifications"
PCV_SOURCE = "https://docs.johnsoncontrols.com/bas/r/Facility-Explorer/en-US/FX-PCV1615/1626/1628/1630-Programmable-VAV-Box-Controllers-Installation-Instructions/H/Accessories/Technical-specifications"
CV_MODEL = "M4-CVM03050-0"
CV_SOURCE = "https://docs.johnsoncontrols.com/bas/r/Metasys/en-US/M4-CV-Series-VAV-Box-Controllers-Installation-Guide/F/13.0/Wiring/Terminal-wiring-guidelines-functions-ratings-and-requirements/Input-and-Output-wiring-guidelines/I/O-terminal-blocks-ratings-and-requirements"
CV_OUTPUTS = {
    "239": ("4", "binary-output", {1: "BO OUT1", 2: "BO OUT2", 3: "BO OUT3"}),
    "241": ("1", "analog-output", {4: "CO OUT1", 5: "CO OUT2"}),
}
MODELS = {
    CV_MODEL: CV_SOURCE,
    "MS-VMA1630-0": VMA_SOURCE,
    "FX-PCV1630-0": PCV_SOURCE,
    "FX-PCV1615-0": PCV_SOURCE,
}
BOUNDARY = (
    "Offline existing-CAF terminal edit only. Native CCT/PCT reopen, validation, "
    "compilation and controller acceptance remain unverified. No controller "
    "program, live value, jumper or wiring is changed."
)


class HardwareMoveRequest(StrictModel):
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    ref: str = Field(min_length=1, max_length=240)
    old_slot: int = Field(ge=1, le=8, strict=True)
    destination_slot: int = Field(ge=1, le=8, strict=True)


class HardwareExportRequest(HardwareMoveRequest):
    plan_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


def _hash(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


class CafHardwareBindings:
    def __init__(self, caf: CafArchive):
        self.caf = caf

    @staticmethod
    def _properties(obj):
        return {p.get("id"): p for p in obj if p.tag == Q + "property"}

    def _scalar(self, props, pid, kind, attributes=None):
        prop = props.get(str(pid))
        scalar = self.caf.scalar(prop)
        if scalar is None or scalar["type"] != kind or scalar["attributes"] != (attributes or {}):
            raise ValueError(f"Hardware property {pid} has an unsupported scalar encoding.")
        return scalar["text"]

    def _network_values_only(self, root_ref, ref, sensor):
        """Recognize a CV SA map whose local destinations are all value objects."""
        bus_ref = f"{root_ref}/307_2"
        bus = self.caf.objects.get(bus_ref)
        if (
            bus is None
            or bus.get("classid") != "307"
            or sensor.get("classVersion") != "1.0"
            or self._scalar(self._properties(bus), 1180, "unsignedByte") != "1"
        ):
            return False
        props = self._properties(sensor)
        num = self._scalar(props, 75, "BACoid", {"id": "910"})
        address = self._scalar(props, 2858, "unsignedByte")
        if (
            not re.fullmatch(r"[0-9]{1,7}", num)
            or int(num) > 4194302
            or sensor.get("objectid") != num
            or ref != f"{bus_ref}.910_{num}"
            or self._scalar(props, 32527, "string") != ref
            or not re.fullmatch(r"[0-9]{1,3}", address)
            or not 1 <= int(address) <= 254
        ):
            return False
        destinations = set()
        for key, child in self.caf.objects.items():
            if not key.startswith(ref + "."):
                continue
            kind = {"165": "2", "168": "5", "141": "19"}.get(child.get("classid"))
            if kind is None or child.get("classVersion") != "1.0":
                return False
            fields = self._properties(child)
            instance = self._scalar(fields, 75, "BACoid", {"id": kind})
            if (
                not re.fullmatch(r"[0-9]{1,7}", instance)
                or int(instance) > 4194302
                or child.get("objectid") != instance
                or not key.endswith(f".{kind}_{instance}")
                or self._scalar(fields, 32527, "string") != key
                or (kind, instance) in destinations
            ):
                return False
            destinations.add((kind, instance))
        mapping = props.get("1248")
        if (
            not destinations
            or mapping is None
            or len(mapping) != 1
            or mapping[0].tag != Q + "data"
            or len(mapping[0]) != 1
            or mapping[0][0].tag != Q + "array"
        ):
            return False
        for row in mapping[0][0]:
            # The nested remote reference may be an AI. Only the first
            # element identifies the local destination.
            if (
                row.tag != Q + "struct"
                or len(row) < 2
                or row[0].tag != Q + "structElement"
                or len(row[0]) != 1
                or row[0][0].tag != Q + "BACoid"
            ):
                return False
            oid = row[0][0]
            key = (oid.get("id"), oid.text)
            if key not in destinations:
                return False
            destinations.remove(key)
        return not destinations

    def _cv_outputs(self, root_ref):
        """Keep physical output slots separate from both UIs and the label suffix."""
        rows, occupied = [], set()
        for ref, obj in self.caf.objects.items():
            cid = obj.get("classid")
            props = self._properties(obj)
            ids = {int(pid) for pid in props}
            if any(pid != str(int(pid)) and int(pid) in {31, 990, 991} for pid in props):
                raise ValueError("Ambiguous CV terminal property number.")
            if cid not in CV_OUTPUTS and cid != "251":
                if ids & {990, 991} or any(
                    re.fullmatch(r"(?:BO|CO|AO)\s*OUT\s*\d+", val.strip(), re.I)
                    for pid, p in props.items()
                    if int(pid) == 31
                    for val in p.itertext()
                ):
                    raise ValueError("Unknown physical record may occupy a CV output.")
                continue
            if obj.get("classVersion") != "1.0" or ids & {3645, 2577, 519}:
                raise ValueError("Unsupported CV output schema or remote host.")
            oid = "1" if cid == "251" else CV_OUTPUTS[cid][0]
            number = self._scalar(props, 75, "BACoid", {"id": oid})
            if (
                not re.fullmatch(r"0|[1-9][0-9]{0,6}", number)
                or int(number) > 4194302
                or obj.get("objectid") != number
                or ref != f"{root_ref}/{oid}_{number}"
                or self._scalar(props, 32527, "string") != ref
            ):
                raise ValueError("Inconsistent local CV output identity.")
            slot = self._scalar(props, 990, "unsignedByte")
            if cid == "251":
                labels = props.get("31")
                if (
                    slot != "6"
                    or self._scalar(props, 991, "unsignedByte") != "7"
                    or labels is None
                    or len(labels) not in {1, 2}
                    or any(
                        d.tag != Q + "data"
                        or len(d) != 1
                        or d[0].tag != Q + "string"
                        or len(d[0])
                        or d[0].text != "BO1-Int,BO2-Int"
                        for d in labels
                    )
                    or occupied & {6, 7}
                ):
                    raise ValueError("Only the fixed internal damper pair is recognized.")
                occupied.update((6, 7))
                continue
            _, kind, labels = CV_OUTPUTS[cid]
            label = self._scalar(props, 31, "string")
            if (
                991 in ids
                or slot not in {str(i) for i in labels}
                or labels[int(slot)] != label
                or int(slot) in occupied
            ):
                raise ValueError("Duplicate or incompatible physical CV output slot or label.")
            occupied.add(int(slot))
            rows.append(
                dict(
                    ref=ref,
                    object=f"{kind},{number}",
                    class_id=cid,
                    slot=int(slot),
                    device_type=label,
                    name=(self.caf.scalar(props.get("2390")) or {}).get("text", ""),
                    movable=True,
                    internal=False,
                    record_sha256=_hash(
                        {"attributes": obj.attrib, "properties": self.caf.properties(ref)}
                    ),
                )
            )
        for row in rows:
            row["candidates"] = sorted(CV_OUTPUTS[row["class_id"]][2].keys() - occupied)
        return rows

    def summary(self):
        result = {
            "profile": "caf-local-ui-bindings/1",
            "source_sha256": self.caf.hash,
            "offline_only": True,
            "native_download": False,
            "boundary": BOUNDARY,
            "supported": False,
            "inputs": [],
            "errors": [],
            "universal_slots": [1, 2, 3],
        }
        try:
            roots = [(r, o) for r, o in self.caf.objects.items() if o.get("classid") == "194"]
            if len(roots) != 1:
                raise ValueError("One observed native controller root is required.")
            root_ref, root = roots[0]
            if root.get("classVersion") != "1.0":
                raise ValueError("Unsupported native controller schema version.")
            root_props = self._properties(root)
            model = self._scalar(root_props, 70, "string")
            result["model"] = model
            if model not in MODELS:
                raise ValueError(
                    "This exact controller model has no supported CAF terminal-edit profile."
                )
            result["capacity_source"] = MODELS[model]
            release = self._scalar(root_props, 12, "string")
            result["release_mode"] = release
            if model == CV_MODEL:
                if (
                    release != "10.6"
                    or self._scalar(root_props, 4128, "unsignedByte") != "67"
                    or self._scalar(root_props, 4129, "unsignedByte") != "65"
                ):
                    raise ValueError(
                        "Expected the observed CV application version 10.6 and formats 67/65."
                    )
                result["outputs"] = self._cv_outputs(root_ref)
                result["profile"] = "caf-cv-terminal-bindings/1"
            elif release not in {"10.1", "10.2"}:
                raise ValueError("Only observed CAF release modes 10.1 and 10.2 are supported.")
            device = self._scalar(root_props, 75, "BACoid", {"id": "8"})
            if (
                not re.fullmatch(r"[0-9]{1,7}", device)
                or int(device) > 4194302
                or str(int(device)) != device
                or root.get("objectid") != device
                or self._scalar(root_props, 32527, "string") != root_ref
            ):
                raise ValueError("Native controller identity or item reference is inconsistent.")
            result["device"] = f"device,{device}"
            if any(
                re.fullmatch(r"0*(?:598|910|243|671|673)", o.get("classid", ""))
                and not (
                    model == CV_MODEL
                    and o.get("classid") == "910"
                    and self._network_values_only(root_ref, ref, o)
                )
                for ref, o in self.caf.objects.items()
            ):
                raise ValueError(
                    "SA/IOM and other hardware classes are outside this local UI edit profile."
                )
            for obj in self.caf.objects.values():
                if obj.get("classid") in {"240", "242"}:
                    continue
                props = {str(int(pid)): prop for pid, prop in self._properties(obj).items()}
                label = (self.caf.scalar(props.get("31")) or {}).get("text", "")
                if "519" in props or re.fullmatch(r"(?:UI|BI|CI)\s+IN\s*[0-9]+", label, re.I):
                    raise ValueError(
                        "Unrecognized physical-looking hardware record could conceal terminal occupancy."
                    )
            occupied = set()
            for ref, obj in self.caf.objects.items():
                cid = obj.get("classid")
                if cid not in {"240", "242"}:
                    continue
                if obj.get("classVersion") != "1.0":
                    raise ValueError("Unsupported physical input schema version.")
                props = self._properties(obj)
                external_type = "0" if cid == "240" else "3"
                instance = self._scalar(props, 75, "BACoid", {"id": external_type})
                if (
                    not re.fullmatch(r"[0-9]{1,7}", instance)
                    or int(instance) > 4194302
                    or str(int(instance)) != instance
                    or obj.get("objectid") != instance
                    or ref != f"{root_ref}/{external_type}_{instance}"
                    or self._scalar(props, 32527, "string") != ref
                ):
                    raise ValueError(
                        "Physical input identity or local parent reference is inconsistent."
                    )
                if {str(int(pid)) for pid in props} & {"3645", "2577"}:
                    raise ValueError(
                        "Explicit SA/device-host bindings cannot be edited by this local profile."
                    )
                label = self._scalar(props, 31, "string")
                text_slot = self._scalar(props, 519, "unsignedByte")
                if not re.fullmatch(r"[0-9]{1,3}", text_slot) or str(int(text_slot)) != text_slot:
                    raise ValueError("Physical input slot has an unsupported encoding.")
                slot = int(text_slot)
                internal = (
                    cid == "240"
                    and label == "AI1-Int"
                    and slot == 4
                    and (self.caf.scalar(props.get("518")) or {}).get("type") == "enum"
                    and (self.caf.scalar(props.get("518")) or {}).get("text") == "9"
                )
                if not internal and (slot not in (1, 2, 3) or label != f"UI IN{slot}"):
                    raise ValueError(
                        "Input terminal is not an observed local universal input or internal DPT."
                    )
                if slot in occupied:
                    raise ValueError("Duplicate physical input slots make assignment ambiguous.")
                occupied.add(slot)
                result["inputs"].append(
                    {
                        "ref": ref,
                        "object": f"{'analog' if cid == '240' else 'binary'}-input,{instance}",
                        "class_id": cid,
                        "slot": slot,
                        "device_type": label,
                        "name": (self.caf.scalar(props.get("2390")) or {}).get("text", ""),
                        "movable": not internal,
                        "internal": internal,
                        "record_sha256": _hash(
                            {"attributes": obj.attrib, "properties": self.caf.properties(ref)}
                        ),
                    }
                )
            if not result["inputs"] or not any(p["movable"] for p in result["inputs"]):
                raise ValueError("No existing local universal input binding is available.")
            if not self.caf._patchable_xml:
                raise ValueError(
                    "Terminal editing requires observed UTF-8/ASCII XML serialization."
                )
            result["unassigned_slots"] = [n for n in (1, 2, 3) if n not in occupied]
            result["supported"] = True
        except ValueError as exc:
            result["errors"].append(str(exc))
            result["unassigned_slots"] = []
        return result

    def preview(self, request):
        request = HardwareMoveRequest.model_validate(
            request.model_dump() if isinstance(request, HardwareMoveRequest) else request
        )
        if request.source_sha256 != self.caf.hash:
            raise ValueError("CAF source hash changed; reopen and review this exact archive.")
        summary = self.summary()
        if not summary["supported"]:
            raise ValueError("; ".join(summary["errors"]))
        outputs = summary.get("outputs", [])
        sources = [p for p in [*summary["inputs"], *outputs] if p["ref"] == request.ref]
        if len(sources) != 1 or not sources[0]["movable"]:
            raise ValueError("Choose a movable local point. Internal hardware is fixed.")
        source = sources[0]
        if source["slot"] != request.old_slot:
            raise ValueError("Original terminal no longer matches the requested baseline.")
        output = source in outputs
        labels = (
            CV_OUTPUTS[source["class_id"]][2]
            if output
            else {n: f"UI IN{n}" for n in summary["universal_slots"]}
        )
        slot_id = 990 if output else 519
        if output and request.destination_slot not in labels:
            raise ValueError("Choose a compatible physical output of the same type.")
        if request.destination_slot not in labels:
            raise ValueError("Destination must be a documented universal input IN1, IN2 or IN3.")
        if (
            request.destination_slot != request.old_slot
            and request.destination_slot
            not in source.get("candidates", summary["unassigned_slots"])
        ):
            raise ValueError("Destination already has an assigned input.")
        if request.destination_slot != request.old_slot:
            # Parsed text alone does not prove a loss-preserving byte splice is
            # possible (for example, a scalar could contain CDATA or comments).
            # Refuse that serialization during review, before offering export.
            props = self._properties(self.caf.objects[request.ref])
            for pid in (str(slot_id), "31"):
                self.caf._scalar_span(props[pid][0][0])
        plan = {
            "profile": "caf-cv-output-relocation/1" if output else "caf-local-ui-relocation/1",
            "source_sha256": self.caf.hash,
            "model": summary["model"],
            "capacity_source": summary["capacity_source"],
            "request": request.model_dump(),
            "source": source,
            "changes": [
                {
                    "ref": request.ref,
                    "property": slot_id,
                    "type": "unsignedByte",
                    "old": str(request.old_slot),
                    "value": str(request.destination_slot),
                },
                {
                    "ref": request.ref,
                    "property": 31,
                    "type": "string",
                    "old": labels[request.old_slot],
                    "value": labels[request.destination_slot],
                },
            ]
            if request.destination_slot != request.old_slot
            else [],
            "preserved": [
                "External object identifier",
                "Object/item references",
                "Output signal configuration" if output else "Input setup and signal curve",
                "Application logic and connections",
                "Unknown properties and XML bytes",
            ],
            "native_validation": "pending",
            "offline_only": True,
            "native_download": False,
            "boundary": BOUNDARY,
        }
        plan["plan_sha256"] = _hash(plan)
        return plan

    def export(self, request):
        request = HardwareExportRequest.model_validate(
            request.model_dump() if isinstance(request, HardwareExportRequest) else request
        )
        plan = self.preview(request.model_dump(exclude={"plan_sha256"}))
        if request.plan_sha256 != plan["plan_sha256"]:
            raise ValueError("CAF terminal plan changed; preview the exact edit again.")
        if not plan["changes"]:
            return self.caf.original, plan
        edits = []
        for change in plan["changes"]:
            props = self._properties(self.caf.objects[change["ref"]])
            prop = props[str(change["property"])]
            a, b, before, after = self.caf._scalar_span(prop[0][0])
            edits.append((a, b, before + change["value"].encode("ascii") + after))
        xml = self.caf.xml
        for a, b, replacement in sorted(edits, reverse=True):
            xml = xml[:a] + replacement + xml[b:]
        data = self.caf._copy_xml(xml)
        verified = CafArchive(data)
        if verified.xml != xml or list(verified.objects) != list(self.caf.objects):
            raise ValueError("Edited CAF failed exact XML/identity readback.")
        actual = CafHardwareBindings(verified).summary()
        if not actual["supported"]:
            raise ValueError("Edited CAF hardware inventory failed readback.")
        before = self.summary()
        expected = copy.deepcopy([*before["inputs"], *before.get("outputs", [])])
        for point in expected:
            if point["ref"] == request.ref:
                point.update(slot=request.destination_slot, device_type=plan["changes"][1]["value"])

        def bindings(rows):
            return [
                {k: v for k, v in p.items() if k not in {"record_sha256", "candidates"}}
                for p in rows
            ]

        if bindings([*actual["inputs"], *actual.get("outputs", [])]) != bindings(expected):
            raise ValueError("Edited CAF changed unexpected hardware bindings.")
        plan["output_sha256"] = hashlib.sha256(data).hexdigest()
        return data, plan
