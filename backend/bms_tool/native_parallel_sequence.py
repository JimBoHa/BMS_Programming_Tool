"""Generate a separate local parallel fan coil gate with the native release-62 primitive set."""

from bacpypes3.primitivedata import (
    Boolean,
    CharacterString,
    Enumerated,
    ObjectIdentifier,
    Real,
    Unsigned,
)

from .moi_identity import sha
from .native_discharge_response import choice
from .native_inline_monitor import atoms, record
from .native_inline_primitives import VERSION, catalogue
from .native_inline_sequence_62 import AlternatingPulseInlineCompiler
from .native_inputs import encoded
from .native_parallel_reheat import topology
from .native_parameter_qualification import qualify_parameter_additions


class ParallelSequence(AlternatingPulseInlineCompiler):
    allow_floating = False
    output_names = frozenset({"HTG-O", "DPR-O", "SF-C"})
    check_fan_output = False

    def body(self):
        super().body()
        if self.check_fan_output or getattr(self, "heat_proof", None) == "fan-command":
            self.bind["fan_output_reader"] = self.output_reader

    def final_airflow(self, checks, running, through_primary):
        if self.check_fan_output:
            from .native_effective_fan import add_output_check

            running, through_primary = add_output_check(self, checks, running, through_primary)
        flow = self.arithmetic("or", "Air across parallel coil", running, through_primary)
        return self.combine([*checks, flow], "and", "Valid parallel airflow proof")

    def physical_sources(self):
        points, self.fan_signals = topology(self.application, self.g)
        return points

    def output_connections(self, enable, valve, permit, output):
        # The upstream heat enable must still be able to start the fan.
        return [(valve, (*output, *valve[2:]))]

    def _enum(self, label, source, value=None):
        """Convert two-state inputs to booleans before crossing Activity boundaries."""
        number = self.alloc()
        cid, fn, port = (539, 22, 513) if value is None else (560, 34, 50083)
        ref = f"{self.rootref}.{cid}_{number}"
        index = self.reg(label, cid, number)
        obj = str(ObjectIdentifier((cid, number)))
        self.root_converters.append(obj)
        children = [(531, 5, 85, Boolean(False)), (528, 19, port, Enumerated(0))]
        fields = {3670: encoded(Enumerated(fn)), 2390: encoded(CharacterString(label))}
        if value is not None:
            fields[518] = encoded(Enumerated(5))
            children.extend(((528, 19, 50084, Enumerated(value)), (526, 2, 637, Real(0))))
        fields[3184] = atoms(Enumerated, [p for _, _, p, _ in children])
        self.added.append(record(cid, number, cid, ref, fields))
        self.allocations.append(obj)
        for cls, typ, pin, default in children:
            num = self.alloc()
            pins = {3365: encoded(Enumerated(pin)), 3113: encoded(default)}
            if cls == 528:
                pins.update({74: encoded(Unsigned(2)), 931: encoded(Enumerated(647))})
            self.added.append(record(cls, num, typ, f"{ref}.{typ}_{num}", pins))
            self.allocations.append(str(ObjectIdentifier((typ, num))))
        self.wire(source, index, port)
        return index, 85

    def coil_airflow(self, primary, ready):
        # The state selector decides first. Requiring current proof at its heat
        # input would make fan startup depend on an already-running fan.
        self.stage = "late"
        q = self.arithmetic
        if getattr(self, "heat_proof", None) in ("fan-status", "fan-command"):
            return self.single_fan_proof(ready)
        request = self.fan_signals["fan_request"]
        status = self.fan_signals["fan_proof"]
        # Reuse a wider AND layout only if the existing native application
        # supplies that exact function, class, setup and typed port inventory.
        self.reductions["and"] = {
            width: item
            for width, item in self.reductions["or"].items()
            if item[0] is self.application
            and self.read(item[1], 3670) == 24
            and self.read(item[1], 518) == 1
        }
        checks = [ready]
        service = []
        quality = []
        for name, ref, source in (
            ("request", "fan_command", request),
            ("status", "fan_status", status),
        ):
            check = self._enum(f"Fan {name} reliable", source)
            flag = self.hardware_reader(
                f"Fan {name} out of service", self.physical[ref], 81, boolean=True, default=True
            )
            quality.append(self.boolean_quality(f"Fan {name}", flag))
            service.append(flag)
            checks.append(check)
        both = q("and", "Both fan service flags reliable", *quality)
        fault = q("or", "Either fan point out of service", *service)
        available = self.select("Both fan points in service", fault, 0.0, 1.0)
        trusted = self.select("Verified fan service or zero", both, available)
        checks.append(q("gt", "Fan service proven", trusted, 0.5))
        return self.checked_airflow(primary, checks, request, status)

    def single_fan_proof(self, ready):
        # Read the contact, or the actual relay value after priorities in a
        # drawing that was explicitly verified to have no status input.
        if self.heat_proof == "fan-status":
            key, label = "fan_status", "Fan current present"
            source = self.fan_signals["fan_proof"]
        else:
            from .native_effective_fan import _sensor, _source

            key, label = "fan_command", "Fan output on"
            device, ref = _source(self)
            if device["class_id"] != 239:
                raise ValueError("The single command gate needs a binary relay.")
            source = _sensor(self, ref, True)
            self.output_reader = source[0]
        valid = self._enum("Fan proof reliable", source)
        active = self._enum(label, source, 1)
        unavailable = self.hardware_reader(
            "Fan proof out of service", self.physical[key], 81, boolean=True, default=True
        )
        healthy = self.boolean_quality("Fan proof service", unavailable)
        normal = self.select("Fan proof in service", unavailable, 0.0, 1.0)
        service = self.arithmetic("gt", "Fan proof service proven", normal, 0.5)
        return self.combine([ready, valid, active, healthy, service], "and", "Required fan proof")

    def checked_airflow(self, primary, checks, request, status):
        q = self.arithmetic
        running = q(
            "and",
            "Fan request with current proof",
            self._enum("Fan requested", request, 1),
            self._enum("Fan current present", status, 1),
        )
        through_primary = self.combine(
            [
                primary,
                self._enum("No fan request", request, 0),
                self._enum("No fan current", status, 0),
            ],
            "and",
            "Primary air without fan request",
        )
        return self.final_airflow(checks, running, through_primary)


class FollowerSequence(ParallelSequence):
    """Limit the received command locally and retain all four bindings to the master."""

    adjustment_source = "HTG-MAXFLOW"

    def __init__(self, files, donor, first, master_instance):
        self.master_instance = master_instance
        super().__init__(files, donor, first)

    def physical_sources(self):
        points, self.fan_signals = topology(
            self.application, self.g, master_instance=self.master_instance
        )
        return points

    def heating_path(self, demand, valve, flow, pressure, dat):
        # A follower lacks the local heat-enable connection. Its existing
        # network request directly feeds the valve. Keep its source intact.
        template = self.member(526, fn=110, name=self.adjustment_source)
        node = self.reader.records[template["ref"]]
        if (
            demand != self.fan_signals["master_heat"]
            or self.read(node, 117) != 84
            or self.read(node, 3807) is not True
        ):
            raise ValueError("Unexpected follower heat request or airflow setting.")
        start = self.order.index(valve["index"])
        if any(self.order.index(b["index"]) >= start for b in (flow, pressure, dat, template)):
            raise ValueError("Follower measurements must precede the valve command.")
        return None, start, start

    def automatic_permit(self, allowed, enable, demand):
        if enable is not None:
            raise ValueError("Unexpected local heating enable on a follower.")
        q = self.arithmetic
        reliable = self.block("reliable", "Master heat request reliable", (513, demand))
        nonzero = q("gt", "Positive master heat request", demand, 0.0)
        bounded = q("ge", "Master request at most 100", 100.0, demand)
        valid = self.combine([reliable, nonzero, bounded], "and", "Valid master heat request")
        return q("and", "Inline automatic heat permitted", allowed, valid)


class ZoneStateSequence(ParallelSequence):
    """Read the existing fan decision after the zone-state conversion."""

    def physical_sources(self):
        points, self.fan_signals = topology(self.application, self.g, zone_state=True)
        return points


class VariableSpeedSequence(ParallelSequence):
    """Read the original selector and PID, leaving their speed and enable wires intact."""

    output_names = frozenset({"HTG-O", "DPR-O", "SF-O"})

    def physical_sources(self):
        points, self.fan_signals = topology(self.application, self.g, variable_speed=True)
        return points

    def checked_airflow(self, primary, checks, request, status):
        q = self.arithmetic
        previous = self.fan_signals["previous_request"]
        speed = self.fan_signals["fan_speed"]
        # The fan loop runs before the selector, from its previous value.
        # A startup or coast-down must not create a one-scan primary-air bypass.
        checks.append(self._enum("Prior fan request reliable", previous))
        current_on = self._enum("Fan requested", request, 1)
        current_off = self._enum("No fan request", request, 0)
        prior_on = self._enum("Previous fan request", previous, 1)
        prior_off = self._enum("Previous fan off", previous, 0)
        checks.extend(
            [
                q("or", "Fan request in range", current_on, current_off),
                q("or", "Prior fan request in range", prior_on, prior_off),
                self.block("reliable", "Fan speed reliable", (513, speed)),
                q("ge", "Nonnegative fan speed", speed, 0.0),
                q("ge", "Fan speed at most 100", 100.0, speed),
            ]
        )
        requested = self.combine(
            [current_on, prior_on, q("gt", "Positive fan speed", speed, 0.0)],
            "or",
            "Fan operation requested",
        )
        running = q(
            "and",
            "Fan request with current proof",
            requested,
            self._enum("Fan current present", status, 1),
        )
        through_primary = self.combine(
            [
                primary,
                current_off,
                prior_off,
                q("ge", "Fan speed at zero", 0.0, speed),
                self._enum("No fan current", status, 0),
            ],
            "and",
            "Primary air without fan request",
        )
        return self.final_airflow(checks, running, through_primary)


def compile_parallel(
    files,
    first_instance,
    *,
    purpose,
    early_taper=False,
    low_gain=False,
    variable_speed=False,
    zone_state=False,
    master_instance=None,
    check_fan_output=False,
):
    if purpose not in ("observe", "control"):
        raise ValueError("Choose an observation or control draft.")
    if (
        type(check_fan_output) is not bool
        or type(variable_speed) is not bool
        or type(zone_state) is not bool
        or sum((variable_speed, zone_state, master_instance is not None)) > 1
    ):
        raise ValueError("Choose one fan profile.")
    args = files, catalogue(files[3]), first_instance
    details = {"profile": "native-parallel-reheat-draft/1"}
    if master_instance is not None:
        from .native_parallel_follower import follower_inputs

        compiler = FollowerSequence(*args, master_instance)
        _, bindings = follower_inputs(compiler.application, compiler.g, master_instance)
        details.update(
            profile="native-follower-reheat-draft/1",
            master_bindings=bindings,
            master_identity_verified=False,
            communication_freshness_verified=False,
        )
    elif zone_state:
        compiler = ZoneStateSequence(*args)
        details["profile"] = "native-zone-state-reheat-draft/1"
    elif variable_speed:
        compiler = VariableSpeedSequence(*args)
        details["profile"] = "native-variable-speed-reheat-draft/1"
    else:
        compiler = ParallelSequence(*args)
    compiler.check_fan_output = check_fan_output
    compiler.response = choice(early_taper, low_gain)
    qualification = qualify_parameter_additions(compiler.application.source, compiler.merge)
    compiler.body()
    image, report = compiler.export(
        shadow=purpose == "observe", grouped=True, position_additions=True, parent_first=True
    )
    if check_fan_output:
        from .moi_identity import MoiIdentity
        from .native_effective_fan import verify_output_reader

        application = MoiIdentity(image)
        root = application.reader.diagram(report["root_ref"], retained_activity_refs=True)
        verify_output_reader(application, {b["index"]: b for b in root["blocks"]}, report)
        details["effective_fan_output"] = {
            "object": report["points"]["fan_command"],
            "property": 85,
            "reader": report["runtime"]["fan_output_reader"],
            "field_verified": False,
        }
    if variable_speed or zone_state or master_instance is not None:
        details = {
            **details,
            "fan_signals": {k: list(v) for k, v in compiler.fan_signals.items()},
            "fan_terminals": {
                k: compiler.read(compiler.physical[k], 31)
                for k in ("fan_command", "fan_status", "duct")
            },
        }
    return image, {
        **details,
        "purpose": purpose,
        "inputs_sha256": {str(i): sha(files[i]) for i in (3, 11, 12)},
        "primitive_catalogue": VERSION,
        "parameter_qualification": qualification,
        "compilation": report,
        "production_transfer_qualified": False,
        "physical_proof_verified": False,
        "controller_queries": False,
    }


def compare_pair(
    files,
    observation,
    control,
    *,
    early_taper=False,
    low_gain=False,
    variable_speed=False,
    zone_state=False,
    master_instance=None,
    check_fan_output=False,
):
    """Independently rebuild both images. Only the valve input may change."""
    from collections import Counter

    from .moi_application import _structs
    from .moi_identity import MoiIdentity
    from .native_inline_monitor import single
    from .native_snapshot_restore import records, value_bytes

    old, new = MoiIdentity(observation), MoiIdentity(control)
    setting = single(
        (
            r
            for r in old.records
            if r["class_id"] == 526
            and old.reader.scalar(r, 2390) == "VLV-LOCKOUT-CFM"
            and old.reader.scalar(r, 3807) is True
        ),
        "One exposed lockout setting is required.",
    )
    first = int(ObjectIdentifier(old.reader.scalar(setting, 75))[1])
    if old.data == new.data:
        raise ValueError("The valve is still on its original connection.")
    a, b = records(old), records(new)
    if list(a) != list(b):
        raise ValueError("The parallel record inventory or order changed.")
    key = single(
        (k for k in a if a[k]["sha256"] != b[k]["sha256"]),
        "Only the root connection record may change.",
    )
    x, y = a[key], b[key]
    if (
        x["class_id"] != 575
        or x["properties"].keys() != y["properties"].keys()
        or {p for p in x["properties"] if value_bytes(old, x, p) != value_bytes(new, y, p)}
        != {3118}
    ):
        raise ValueError("A property outside the root connection list differs.")

    def wires(r):
        return Counter(
            tuple(map(int, e)) for e in _structs(r["properties"][3118]["tags"], (Unsigned,) * 4)
        )

    left, right = wires(x), wires(y)
    before = single((left - right).elements(), "Expected one changed supply wire.")
    after = single((right - left).elements(), "Expected one new supply wire.")
    root = new.reader.scalar(y, 32527)
    blocks = new.reader.diagram(root, retained_activity_refs=True)["blocks"]
    if (
        before[2:] != after[2:]
        or after[3] != 7000
        or after[1] != 85
        or (
            blocks[after[2]]["class_id"],
            blocks[after[2]]["name"],
            blocks[after[0]]["class_id"],
            blocks[after[0]]["name"],
        )
        != (555, "HTG-O", 562, "Inline protected valve command")
    ):
        raise ValueError("Only the physical heating valve input may be connected.")
    for role, doc in (("observe", old), ("control", new)):
        image, _ = compile_parallel(
            files,
            first,
            purpose=role,
            early_taper=early_taper,
            low_gain=low_gain,
            variable_speed=variable_speed,
            zone_state=zone_state,
            master_instance=master_instance,
            check_fan_output=check_fan_output,
        )
        if MoiIdentity(image).data != doc.data:
            raise ValueError("The drawing cannot be reproduced from the selected source files.")
    return {
        "destination": "HTG-O",
        "fan_wiring_unchanged": True,
        "changed_connections": 1,
        "before": list(before),
        "after": list(after),
        "observed_sha256": sha(old.data),
        "controlled_sha256": sha(new.data),
    }
