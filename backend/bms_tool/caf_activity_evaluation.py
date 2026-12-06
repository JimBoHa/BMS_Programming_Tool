"""Evaluate one declared native activity pass with explicit input and prior-memory values."""

import math
import operator
import struct

from .caf import CafArchive, Q
from .caf_graph import CafGraph, _collection, _properties
from .moi_identity import seal

# (native class, standard component): operation, setup enumeration, input pin types, output type.
F, B = "Float", "Boolean"
SCALAR = {526: (F, True), 527: (F, False), 530: (B, True), 531: (B, False)}
BOUNDARY = {(526, 230), (527, 233), (530, 232), (531, 235)}
BINARY = {7000: F, 7001: F}
LOGIC = {7000: B, 7001: B}
COMPARE = {50083: F, 50084: F, 637: F}
OPS = {
    (539, 21): ("quality", None, {513: F}, B),
    (539, 23): ("quality", None, {513: B}, B),
    (538, 79): ("memory", None, {513: F}, F),
    (538, 81): ("memory", None, {513: B}, B),
    (562, 14): ("select", None, {961: B, 7000: F, 7001: F}, F),
    (559, 24): ("and", (286, 1), LOGIC, B),
    (559, 25): ("or", (286, 2), LOGIC, B),
    (559, 26): ("xor", (286, 3), LOGIC, B),
    (560, 28): ("gt", (287, 1), COMPARE, B),
    (560, 32): ("ge", (287, 3), COMPARE, B),
    (561, 41): ("add", (288, 14), BINARY, F),
    (561, 43): ("sub", (288, 13), BINARY, F),
    (561, 40): ("mul", (288, 15), BINARY, F),
    (561, 42): ("div", (288, 12), BINARY, F),
    (561, 58): ("max", (288, 17), BINARY, F),
    (561, 59): ("min", (288, 18), BINARY, F),
}
CALCULATE = {
    "and": operator.and_,
    "or": operator.or_,
    "xor": operator.xor,
    "gt": operator.gt,
    "ge": operator.ge,
    "add": operator.add,
    "sub": operator.sub,
    "mul": operator.mul,
    "div": operator.truediv,
    "max": max,
    "min": min,
}


def checked_number(value):
    if type(value) not in (float, int):
        raise ValueError("Float inputs require finite numeric values.")
    try:
        result = struct.unpack(">f", struct.pack(">f", value))[0]
    except (OverflowError, ValueError, struct.error) as exc:
        raise ValueError("Value exceeds the native Real range.") from exc
    if not math.isfinite(result) or (value != 0 and result == 0):
        raise ValueError("Value exceeds the supported finite Real range.")
    return result


def native_enum(caf, obj, pid, domain):
    val = caf.scalar(obj.find(Q + f"property[@id='{pid}']"))
    if (
        not val
        or val["type"] != "enum"
        or val["attributes"] != {"set": str(domain)}
        or not val["text"].isascii()
        or not val["text"].isdigit()
        or len(val["text"]) > 7
    ):
        raise ValueError(f"Property {pid} lacks its expected native enumeration.")
    return int(val["text"])


def stored(caf, obj, kind):
    val = caf.scalar(obj.find(Q + "property[@id='3113']"))
    if not val or val["attributes"] or val["type"] != {F: "float", B: "boolean"}[kind]:
        raise ValueError("A primitive pin lacks its typed stored default.")
    if kind == F:
        return checked_number(float(val["text"]))
    if val["text"] not in ("0", "1", "true", "false"):
        raise ValueError("Invalid native Boolean default.")
    return val["text"] in ("1", "true")


class Activity:
    def __init__(self, caf: CafArchive, ref: str):
        self.caf, self.ref = caf, ref
        roots = [
            o
            for k, o in caf.objects.items()
            if "/" not in k
            and o.find(f"{Q}property[@id='75']/{Q}data/{Q}BACoid[@id='8']") is not None
        ]
        if len(roots) != 1 or any(
            caf.scalar(roots[0].find(Q + f"property[@id='{p}']"))
            != {"type": "unsignedByte", "attributes": {}, "text": "62"}
            for p in (4128, 4129)
        ):
            raise ValueError("This evaluator supports a declared native ACS/DMCS 62/62 CAF.")
        graph = CafGraph(caf).diagram(ref)
        if (
            graph["class_id"] != "536"
            or not graph["observed_version"]
            or native_enum(caf, caf.objects[ref], 3670, 432) != 0
        ):
            raise ValueError("Choose a version 1.0 standard Control Activity.")
        if not 1 <= len(graph["blocks"]) <= 256 or len(graph["connections"]) > 2048:
            raise ValueError("Activity exceeds the single-pass size limit.")
        self.blocks = {}
        self.inputs = {}
        self.outputs = {}
        self.state = {}
        self.wires = {}
        children = {}
        for path, obj in caf.objects.items():
            owner = path.rpartition(".")[0]
            children.setdefault(owner, []).append(obj)
        boundary = set()
        for block in graph["blocks"]:
            key, cid = block["ref"], int(block["class_id"])
            obj = caf.objects[key]
            if block["class_version"] != "1.0":
                raise ValueError("Unsupported native block version.")
            fn = native_enum(caf, obj, 3670, 433 if cid in SCALAR else 432)
            info = dict(ref=key, name=block["name"])
            if (cid, fn) in BOUNDARY:
                kind, enter = SCALAR[cid]
                port = native_enum(caf, obj, 3365, 509)
                if port in boundary or port // 1000 != (7 if enter else 8) or children.get(key):
                    raise ValueError("Invalid or duplicate activity interface boundary.")
                boundary.add(port)
                (self.inputs if enter else self.outputs)[key] = {**info, "kind": kind, "port": port}
                self.blocks[key] = (
                    "input" if enter else "output",
                    {} if enter else {513: kind},
                    663 if enter else None,
                    kind,
                    {},
                )
                continue
            signature = OPS.get((cid, fn))
            if signature is None:
                raise ValueError(
                    f"Activity contains unsupported native class/component {cid}/{fn}."
                )
            operation, setup, pins, kind = signature
            if setup is not None and native_enum(caf, obj, 518, setup[0]) != setup[1]:
                raise ValueError("Native setup differs from the recorded component.")
            if setup is None and obj.find(Q + "property[@id='518']") is not None:
                raise ValueError("Unsupported additional setup on the native component.")
            required = {**pins, 85: kind}
            defaults = {}
            for child in children.get(key, []):
                pin = native_enum(caf, child, 3365, 509)
                typ = SCALAR.get(int(child.get("classid", "-1")))
                if (
                    pin not in required
                    or pin in defaults
                    or typ != (required[pin], pin != 85)
                    or child.get("classVersion") != "1.0"
                ):
                    raise ValueError("Unrecognized or ambiguous typed primitive pin layout.")
                defaults[pin] = stored(caf, child, required[pin])
            if defaults.keys() != required.keys():
                raise ValueError("Primitive inputs or its output pin are absent.")
            if operation == "memory":
                self.state[key] = {**info, "kind": kind, "stored": defaults[85]}
            self.blocks[key] = (operation, pins, 85, kind, defaults)
        declared = _collection(_properties(caf.objects[ref]), "3184", "array")
        if (
            any(v.tag != Q + "enum" or v.attrib != {"set": "509"} or list(v) for v in declared)
            or len(declared) != len(boundary)
            or {int(v.text or "-1") for v in declared} != boundary
        ):
            raise ValueError("Activity boundaries do not match its declared interface.")
        self.order = [graph["blocks"][i]["ref"] for i in graph["execution_order"]]
        ranks = {r: i for i, r in enumerate(self.order)}
        for w in graph["connections"]:
            src, dst, sp, dp = w["source_ref"], w["target_ref"], w["source_port"], w["target_port"]
            src_op, _, out_port, out_type, _ = self.blocks[src]
            dest_op, ports, _, _, _ = self.blocks[dst]
            if sp != out_port or ports.get(dp) != out_type or (dst, dp) in self.wires:
                raise ValueError("Activity has incompatible ports or multiple writers.")
            if ranks[src] >= ranks[dst] and src_op != "memory" and dest_op != "memory":
                raise ValueError("Backward combinational wire needs native scheduling evidence.")
            self.wires[dst, dp] = src
        if not self.outputs or any((r, 513) not in self.wires for r in self.outputs):
            raise ValueError("A declared activity output has no connected source.")

    def profile(self):
        return {
            "source_sha256": self.caf.hash,
            "diagram": self.ref,
            "inputs": list(self.inputs.values()),
            "outputs": list(self.outputs.values()),
            "memory": list(self.state.values()),
            "blocks": len(self.blocks),
            "wires": len(self.wires),
            "mode": "one-explicit-activity-pass",
            "field_writes": False,
        }

    @staticmethod
    def supplied(entries, fields):
        if not isinstance(entries, dict) or entries.keys() != fields.keys():
            raise ValueError("Supply exactly the listed input and prior-memory references.")
        result = {}
        for name, v in entries.items():
            if (
                not isinstance(v, dict)
                or v.keys() != {"value", "reliable"}
                or type(v["reliable"]) is not bool
            ):
                raise ValueError("Every value requires an explicit reliability flag.")
            value = v["value"]
            if fields[name]["kind"] == F:
                value = checked_number(value)
            elif type(value) is not bool:
                raise ValueError("Boolean ports require true or false.")
            result[name] = (value, v["reliable"])
        return result

    def evaluate(self, inputs, memory):
        signals = {**self.supplied(inputs, self.inputs), **self.supplied(memory, self.state)}

        def read(ref, pin):
            source = self.wires.get((ref, pin))
            return signals[source] if source is not None else (self.blocks[ref][4][pin], True)

        for ref in self.order:
            op, _, _, kind, _ = self.blocks[ref]
            if op in ("input", "memory"):
                continue
            if op == "output":
                result = read(ref, 513)
            elif op == "quality":
                result = (read(ref, 513)[1], True)
            elif op == "select":
                select, ok = read(ref, 961)
                value, selected_ok = read(ref, 7001 if select else 7000)
                result = (value, ok and selected_ok)
            else:
                if op in ("gt", "ge"):
                    if read(ref, 637) != (0, True):
                        raise ValueError(
                            "A nonzero or unreliable comparison differential requires hysteresis state."
                        )
                    a, aq = read(ref, 50083)
                    b, bq = read(ref, 50084)
                else:
                    a, aq = read(ref, 7000)
                    b, bq = read(ref, 7001)
                if op == "div" and b == 0:
                    raise ValueError("Division by zero needs native runtime behavior.")
                value = CALCULATE[op](a, b)
                result = (checked_number(value) if kind == F else value, aq and bq)
            signals[ref] = result

        def as_value(pair):
            return dict(value=pair[0], reliable=pair[1])

        response = {
            "source_sha256": self.caf.hash,
            "diagram": self.ref,
            "input_sha256": seal({"inputs": inputs, "memory": memory}),
            "outputs": {r: as_value(signals[r]) for r in self.outputs},
            "next_memory": {r: as_value(read(r, 513)) for r in self.state},
            "field_writes": False,
            "native_runtime_executed": False,
        }
        return response
