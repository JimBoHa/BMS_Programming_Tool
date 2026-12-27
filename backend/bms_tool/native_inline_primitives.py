"""Build the typed block templates used only by the offline release-62 draft compiler."""

from bacpypes3.primitivedata import Boolean, Enumerated, Real, Unsigned

from .moi_identity import MoiIdentity
from .native_inline_monitor import MODELS, atoms, record
from .native_inline_sequence import SPECS
from .native_inputs import archive, encoded

VERSION = "inline-primitives-62/1"
FIRMWARE = {"6.2.0.1054", "6.2.2.6"}
PORT_TYPES = {
    526: (2, Real),
    527: (2, Real),
    528: (19, Enumerated),
    530: (5, Boolean),
    531: (5, Boolean),
}


def supports(identity):
    return (
        identity.get("vendor-identifier") == 5
        and identity.get("model-name") in MODELS
        and identity.get("firmware-revision") in FIRMWARE
    )


def catalogue(image):
    source = MoiIdentity(image)
    if (
        source.summary()["format_versions"] != {"acs": 62, "dmcs": 62}
        or source.summary()["model"] not in MODELS
    ):
        raise ValueError("The built-in logic blocks require a supported release-62 application.")
    return _templates(source)


def _templates(source):
    # The compiler compares the two archive envelopes. Only the device header
    # comes from the selected archive; this temporary catalogue is never exported.
    rows = [source.data[source.root["offset"] : source.root["end_offset"]]]
    index = 0
    for name, (function, cls, setup, ports) in SPECS.items():
        index += 1
        parent = f"library/{name}"
        visible = (513, 1080, 85) if name == "timer" else ports.keys()
        fields = {3670: encoded(Enumerated(function)), 3184: atoms(Enumerated, visible)}
        if setup is not None:
            fields[518] = encoded(Enumerated(setup))
        if name == "select":
            fields.update({2381: atoms(Unsigned, (0, 2)), 3122: encoded(Unsigned(1))})
        rows.append(record(cls, index, cls, parent, fields))
        # Keep the output declaration first, as in release-62 native block records.
        for pin in (85, *(p for p in ports if p != 85)):
            index += 1
            cid = ports[pin]
            public_type, datatype = PORT_TYPES[cid]
            props = {3365: encoded(Enumerated(pin)), 3113: encoded(datatype(0))}
            if name == "timer":
                if pin in (518, 1083):
                    states, enum_set = (9, 21) if pin == 518 else (2, 22)
                    props.update(
                        {74: encoded(Unsigned(states)), 931: encoded(Enumerated(enum_set))}
                    )
                elif pin in (1080, 1081):
                    props.update({117: encoded(Enumerated(73)), 661: encoded(Enumerated(6))})
            rows.append(record(cid, index, public_type, f"{parent}.{public_type}_{index}", props))
    return archive(source, rows)
