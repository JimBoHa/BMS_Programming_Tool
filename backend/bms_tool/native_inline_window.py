"""Small, output-independent trials of the legacy one-second airflow sampler."""

from bacpypes3.primitivedata import Unsigned

from .native_inline_register import primitive_factory

MODES = ("off", "airflow-edge", "clock-30", "airflow-30")


async def check_unoccupied(native, session, oid, name, slots):
    """Require a single, explicitly coordinated schedule with an identical local fallback."""
    read = native.path._read
    if (
        name != "OCC-SCHEDULE"
        or len(slots) != 16
        or [i for i, slot in enumerate(slots, 1) if slot._choice != "null"] != [15]
        or slots[14]._choice != "unsigned"
        or int(slots[14].unsigned) != 2
        or bool(await read(session, oid, "out-of-service"))
        or int(await read(session, oid, "reliability")) != 0
        or int(await read(session, oid, "present-value")) != 2
        or int(await read(session, oid, "relinquish-default")) != 2
    ):
        raise ValueError("The reviewed priority 15 Unoccupied input or its fallback has changed.")
    labels = list(await read(session, oid, "state-text"))
    if len(labels) < 2 or str(labels[1]).strip().casefold() != "unoccupied":
        raise ValueError("The selected schedule does not identify state 2 as Unoccupied.")


def compact_diagnostic(compilation):
    probe = compilation.get("window_probe", {})
    return (
        probe.get("revision") == 2
        and probe.get("mode") in ("clock-30", "airflow-30")
        and probe.get("sum_inputs") == 3
        and probe.get("controls_outputs") is False
        and probe.get("window_seconds") == 30
        and len(probe.get("samples", ())) == 30
        and len(set(probe["samples"])) == 30
        and probe.get("sample_period_seconds") == 1
    )


async def check_capacity(native, session, identity, compilation):
    """Count existing allocations as well as every new block and pin."""
    if (
        not (
            identity["firmware-revision"] == "6.2.0.1054"
            or identity["firmware-revision"] == "6.2.2.6"
            and compact_diagnostic(compilation)
        )
        or "floating_valve" in compilation
        or "sampling_register" in compilation
    ):
        raise ValueError("Window observation needs the proportional 62/62 clock profile.")
    resources = compilation["window_probe"]["resources"]
    fan = compilation.get("parallel_fan") is True
    if fan and (
        not compact_diagnostic(compilation)
        or not {"fan_command", "fan_status"}.issubset(compilation.get("points", {}))
        or not 0 < compilation["new_records"] <= 600
        or not 0 < resources["records"] - compilation["new_records"] <= 1300
        or compilation.get("expanded_increase", 0) <= 0
    ):
        raise ValueError("Outside the separate parallel fan observation envelope.")
    # Commissioning envelope for this fixed diagnostic, not a loader specification.
    if (
        resources["root_members"] > 200
        or resources["records"] > (1900 if fan else 1800)
        or resources["root_bytes"] > 5500
    ):
        raise ValueError("Window diagnostic exceeds its reviewed drawing or record envelope.")

    async def read(pid):
        return int(await native.input_atomic(session, identity["device"], pid, Unsigned))

    maximum, used, free = await read(1291), await read(1292), await read(863)
    if fan and free <= compilation["expanded_increase"]:
        raise ValueError("Insufficient space for the complete parallel fan observation.")
    new = len(compilation["added_objects"])
    if not 0 < used < maximum or new != compilation["new_records"] or free <= 0:
        raise ValueError("The live object budget or memory reading is inconsistent.")
    if used < resources["records"] - new - 1 or (used + new) * 100 > maximum * 85:
        raise ValueError("The window exceeds the live diagnostic allocation budget.")
    return {
        "allocated": used,
        "maximum": maximum,
        "projected": used + new,
        "free_object_memory_before": free,
        "runtime_fit_proven": False,
    }


def append_window(
    app, root, add, first, clock, previous, mode, airflow, *, revision=2, compact=False
):
    """Keep the last reading of each completed countdown second.

    Logic is event driven. The one-minute timer already in the clock diagnostic
    supplies both the trigger and the address. Run the same bank with the known
    countdown as its input before interpreting an unknown field signal. These
    witnesses deliberately never gate a valve or declare data fit for control.
    """
    if revision not in (1, 2) or mode not in MODES[1:] or (airflow is None) != (mode == "clock-30"):
        raise ValueError("Select the captured source for this window observation.")
    if compact and (revision != 2 or mode not in ("clock-30", "airflow-30")):
        raise ValueError("The three-input sum requires a completed-second window.")
    create = primitive_factory(app, root, add)
    ports, wires = {}, []

    def block(kind, name, **inputs):
        idx = first + len(ports)
        defaults = {}
        for key, value in inputs.items():
            port = int(key.removeprefix("p"))
            if isinstance(value, tuple):
                wires.append((*value, idx, port))
            else:
                defaults[port] = value
        ports[idx] = create(kind, name, defaults)
        return idx, 85

    def oid(pair):
        return ports[pair[0]]

    def select(name, test, yes, no):
        return block("select", name, p961=test, p7001=yes, p7000=no)

    def hold(name, gate, signal, *, inverted=False):
        cell = block("prevF", name + " memory")
        value = select(name, gate, cell, signal) if inverted else select(name, gate, signal, cell)
        wires.append((*value, cell[0], 513))
        return value

    def phase(source, name):
        # Some cycles expose both zero and the reload value, in a single second.
        rollover = block("ge", name + " reload", p50083=source, p50084=60.0)
        return select(name, rollover, 0.0, source)

    current = phase(clock, "Window second")

    def fold(source, step, label):
        upper = block("ge", label + " upper", p50083=source, p50084=step - 0.5)
        lower = block("sub", label + " shift", p7000=source, p7001=float(step))
        return select(label, upper, lower, source)

    incoming = current if airflow is None else airflow
    if revision == 1:
        # Historical receipt replay only. A previous-execution value can
        # already equal the new timer reading before any comparison sees it.
        last = phase(previous, "Previous second")
        same = block("equal", "Same second", p50083=current, p50084=last, p637=0.0)
        edge = block("xor", "Sample now", p7000=same, p7001=True)
        sampled = hold("Edge sample", edge, incoming)
    else:
        # Keep the gate high for the entire second. The inactive track is
        # stable even if the input changes between two timer notifications.
        address = fold(current, 30, "Sample address")
        bit = address
        for step in (16, 8, 4, 2):
            bit = fold(bit, step, f"Remainder {step}")
        odd = block("ge", "Odd second", p50083=bit, p50084=0.5)
        a = hold("Track even", odd, incoming, inverted=True)
        b = hold("Track odd", odd, incoming)
        sampled = select("Completed second", odd, a, b)
    trial = {
        "mode": mode,
        "clock_seconds": 60,
        "sample_period_seconds": 1,
        "sample": oid(sampled),
        "phase": oid(current),
        "controls_outputs": False,
    }
    if revision == 2:
        trial.update(
            revision=2,
            source_period="last-completed-second",
            even_track=oid(a),
            odd_track=oid(b),
            odd=oid(odd),
        )
    if mode == "airflow-edge":
        return wires, trial

    if revision == 1:
        upper = block("ge", "Second half", p50083=current, p50084=30.0)
        lower = block("sub", "Shift 30 seconds", p7000=current, p7001=30.0)
        address = select("Sample address", upper, lower, current)
    slots = []
    for i in range(30):
        gate = block("equal", f"Select {i:02}", p50083=address, p50084=float(i), p637=0.0)
        slots.append(hold(f"Slot {i:02}", gate, sampled))

    # Keep all thirty registers. A 30 -> 10 -> 4 -> 2 -> 1 reduction needs
    # fourteen ternary blocks and one binary block. Old receipts remain binary.
    level, serial = slots, 0
    width = 3 if compact else 2
    if compact:
        trial["sum_inputs"] = width
    while len(level) > 1:
        layer = []
        for i in range(0, len(level), width):
            chunk = level[i : i + width]
            if len(chunk) == 1:
                layer.extend(chunk)
                continue
            inputs = {f"p{7000 + pin}": signal for pin, signal in enumerate(chunk)}
            term = block("add3" if len(chunk) == 3 else "add", f"Sum {serial:02}", **inputs)
            layer.append(term)
            serial += 1
        level = layer
    mean = block("div", "30 second mean", p7000=level[0], p7001=30.0)
    trial.update(
        address=oid(address),
        samples=[oid(slot) for slot in slots],
        mean=oid(mean),
        window_seconds=30,
    )
    return wires, trial
