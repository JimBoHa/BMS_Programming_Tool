"""Optional independent fan output observation for parallel reheat drawings."""

from bacpypes3.primitivedata import (
    Boolean,
    CharacterString,
    Enumerated,
    ObjectIdentifier,
    Real,
    Unsigned,
)

from .moi_application import _atomic
from .native_inline_monitor import atoms, record, single
from .native_inputs import encoded, raw_property, record_instance

LABEL = "Effective fan output"


def _source(compiler):
    fan = compiler.physical["fan_command"]
    ref = compiler.read(fan, 32527)
    if (
        fan["class_id"] not in (239, 241)
        or not isinstance(ref, str)
        or not ref.startswith(compiler.application.ref + "/")
        or ".." in ref
        or single(
            (r for r in compiler.application.records if compiler.read(r, 32527) == ref),
            "The fan output needs a unique item reference.",
        )
        is not fan
    ):
        raise ValueError("The effective fan signal needs the checked local output.")
    return fan, ref


def _reference(ref):
    return b"\x3e" + encoded(CharacterString(ref)) + b"\x4e\x4f" + encoded(Enumerated(85)) + b"\x3f"


def _sensor(compiler, ref, binary):
    # Read property 85 on the physical output. An upstream selector cannot
    # see a different command that wins at a higher BACnet priority.
    i = compiler.alloc()
    node = compiler.reg(LABEL, 556, i)
    stem = f"{compiler.rootref}.556_{i}"

    def add(cid, number, kind, path, fields):
        compiler.added.append(record(cid, number, kind, path, fields))
        compiler.allocations.append(str(ObjectIdentifier((kind, number))))

    add(
        556,
        i,
        556,
        stem,
        {
            2390: encoded(CharacterString(LABEL)),
            3114: encoded(Boolean(False)),
            3184: atoms(Enumerated, [8000, 86]),
            3399: _reference(ref),
            3579: encoded(Unsigned(10 if binary else 0)),
            3670: encoded(Enumerated(90 if binary else 89)),
        },
    )
    n = compiler.alloc()
    if binary:
        add(
            529,
            n,
            19,
            f"{stem}.19_{n}",
            {
                3365: encoded(Enumerated(8000)),
                74: encoded(Unsigned(2)),
                931: encoded(Enumerated(647)),
                3113: encoded(Enumerated(0)),
            },
        )
    else:
        add(
            527,
            n,
            2,
            f"{stem}.2_{n}",
            {
                3365: encoded(Enumerated(8000)),
                3113: encoded(Real(0)),
                22: encoded(Real(0)),
                117: encoded(Enumerated(98)),
                661: encoded(Enumerated(4)),
                3930: encoded(Boolean(False)),
            },
        )
    n = compiler.alloc()
    add(527, n, 2, f"{stem}.2_{n}", {3365: encoded(Enumerated(86)), 661: encoded(Enumerated(6))})
    return node, 8000


def add_output_check(compiler, checks, running, primary):
    fan, reference = _source(compiler)
    binary = fan["class_id"] == 239
    q = compiler.arithmetic
    signal = _sensor(compiler, reference, binary)
    compiler.output_reader = signal[0]
    if binary:
        checks.append(compiler._enum("Fan output reliable", signal))
        on = compiler._enum("Fan output on", signal, 1)
        off = compiler._enum("Fan output off", signal, 0)
    else:
        checks.extend(
            [
                compiler.block("reliable", "Fan output reliable", (513, signal)),
                q("ge", "Effective speed nonnegative", signal, 0.0),
                q("ge", "Effective speed at most 100", 100.0, signal),
            ]
        )
        on = q("gt", "Fan output on", signal, 0.0)
        off = q("ge", "Fan output off", 0.0, signal)
    # This is in series with both original branches. A requested start with
    # no contact still locks out heat if a higher priority holds the fan off.
    return (
        q("and", "Fan output and current agree on", running, on),
        q("and", "Fan output and current agree off", primary, off),
    )


def verify_output_reader(application, blocks, report):
    """Keep the typed reader at the root and bind it to the fan, never its contact."""

    def require_field(row, prop, kind, expected):
        tags = row["properties"].get(prop, {}).get("tags", [])
        if len(tags) != 1 or _atomic(tags[0], kind) != expected:
            raise ValueError("An effective fan reader field differs in type or value.")

    value = application.reader.scalar
    expected = report["runtime"]["fan_output_reader"]
    node = single(
        (n for n, b in blocks.items() if b["object"] == expected),
        "The fan output reader must be unique in the root drawing.",
    )
    item = application.reader.records[blocks[node]["ref"]]
    output = single(
        (
            r
            for r in application.records
            if r["class_id"] in (239, 241) and value(r, 75) == report["points"]["fan_command"]
        ),
        "The selected fan output is missing or ambiguous.",
    )
    binary = output["class_id"] == 239
    if (
        item["class_id"] != 556
        or value(item, 2390) != LABEL
        or value(output, 2390) != ("SF-C" if binary else "SF-O")
        or expected not in report["added_objects"]
    ):
        raise ValueError("The effective fan reader differs from the selected output.")
    require_field(item, 3670, Enumerated, 90 if binary else 89)
    require_field(item, 3579, Unsigned, 10 if binary else 0)
    # A generic sensor gets a new identifier, unlike a physical input's own
    # sensor block. Require the exact reference bytes and both identities.
    ref = value(output, 32527)
    if (
        not isinstance(ref, str)
        or not ref.startswith(application.ref + "/")
        or ".." in ref
        or raw_property(application, item, 3399) != _reference(ref) + b"\x2f"
        or record_instance(application, item) != ObjectIdentifier(expected)[1]
        or record_instance(application, output)
        != ObjectIdentifier(report["points"]["fan_command"])[1]
        or sum(value(r, 32527) == ref for r in application.records) != 1
    ):
        raise ValueError("The fan output sensor must read the original fan command locally.")
    child = single(
        (
            c
            for ref, c in application.reader.records.items()
            if ref.rpartition(".")[0] == blocks[node]["ref"] and value(c, 3365) == 8000
        ),
        "The effective fan reader needs one typed output pin.",
    )
    if child["class_id"] != (529 if binary else 527):
        raise ValueError("The effective fan reader pin type changed.")
    if binary:
        require_field(child, 74, Unsigned, 2)
        require_field(child, 931, Enumerated, 647)
    else:
        require_field(child, 117, Enumerated, 98)
    return node
