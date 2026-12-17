"""Decode tagged native properties using their actual controller release declarations."""

import re
from xml.etree.ElementTree import Element, SubElement

from bacpypes3.primitivedata import (
    Boolean,
    Double,
    Enumerated,
    Integer,
    ObjectIdentifier,
    Real,
    TagClass,
    Unsigned,
)

from .moi_application import _atomic
from .native_caf_schema import Shape

INTEGERS = {
    "unsignedByte": (0, 255),
    "unsignedShort": (0, 65535),
    "unsignedLong": (0, 4294967295),
    "short": (-32768, 32767),
    "long": (-2147483648, 2147483647),
}
SCALARS = {
    "boolean": Boolean,
    "float": Real,
    "double": Double,
    "enum": Enumerated,
    "BACoid": ObjectIdentifier,
}
NUMERIC = {4: "float", 5: "double", 9: "enum"}
COMPOSITES = {"struct", "array", "listof", "attrref", "objref"}
INVALID_XML = re.compile(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


class NativeValue:
    def __init__(self, tags, *, cv=False):
        self.cv = cv
        self.tags = tags
        self.at = 0

    def take(self):
        if self.at == len(self.tags):
            raise ValueError("Incomplete native property.")
        tag = self.tags[self.at]
        self.at += 1
        return tag

    def boundary(self, kind, depth):
        tag = self.take()
        if tag.tag_class != kind or tag.tag_number != depth:
            raise ValueError("Native structure does not match the release declaration.")

    def text(self):
        tag = self.take()
        if tag.tag_class != TagClass.application or tag.tag_number != 7 or not tag.tag_data:
            raise ValueError("Expected a native character string.")
        codecs = {0: "utf-8", 4: "utf-16-be", 5: "latin-1"}
        encoding = codecs.get(tag.tag_data[0])
        if encoding is None:
            raise ValueError("Unsupported native character encoding.")
        value = tag.tag_data[1:].decode(encoding)
        if INVALID_XML.search(value):
            raise ValueError("Native text contains a character that CAF XML cannot represent.")
        return value

    def read(self, definition, depth=2):
        kind = definition.kind
        enclosed = depth > 2 and kind in COMPOSITES
        if enclosed:
            self.boundary(TagClass.opening, depth)
        element = Element(kind)
        if kind in ("array", "listof"):
            while self.at < len(self.tags) and self.tags[self.at].tag_class != TagClass.closing:
                element.append(self.read(definition.fields[0], depth + 1))
        elif kind == "struct":
            for field in definition.fields:
                SubElement(element, "structElement").append(self.read(field, depth + 1))
        elif kind in ("attrref", "objref"):
            element.text = self.text()
            # The wire reference includes a path suffix. An empty suffix is the observed
            # local-object form. No other route may silently turn into a local reference.
            self.boundary(TagClass.opening, depth + 1)
            self.boundary(TagClass.closing, depth + 1)
            if kind == "attrref":
                element.set("id", str(int(_atomic(self.take(), Enumerated))))
        elif kind == "string":
            element.text = self.text()
        else:
            self.scalar(element, definition)
        if enclosed:
            self.boundary(TagClass.closing, depth)
        return element

    def scalar(self, element, definition):
        tag = self.take()
        if tag.tag_class != TagClass.application:
            raise ValueError("Expected an application tag for a release scalar.")
        kind = definition.kind
        if kind == "numeric":
            kind = NUMERIC.get(tag.tag_number)
            if kind is None:
                raise ValueError("Unsupported concrete type for a variant numeric value.")
            element.tag = kind
        if kind in INTEGERS:
            lo, hi = INTEGERS[kind]
            val = int(_atomic(tag, Unsigned if lo == 0 else Integer))
            if not lo <= val <= hi:
                raise ValueError("Integer exceeds the release property's width.")
            element.text = str(val)
        elif kind in SCALARS:
            value = _atomic(tag, SCALARS[kind])
            if kind == "BACoid":
                element.set("id", str(int(value[0])))
                element.text = str(int(value[1]))
            elif kind == "enum":
                element.set("set", definition.enum_set)
                element.text = str(int(value))
            elif kind == "boolean":
                element.text = str(int(value))
            else:
                element.text = repr(float(value))
        elif self.cv and kind == "bits" and tag.tag_number == 8 and tag.tag_data:
            unused, *octets = tag.tag_data
            if unused > 7 or (unused and (not octets or octets[-1] & ((1 << unused) - 1))):
                raise ValueError("Invalid native bit string padding.")
            width = len(octets) * 8 - unused
            if definition.bit_width is not None and definition.bit_width != width:
                raise ValueError("Native bit string width differs from the release declaration.")
            if definition.enum_set:
                element.set("set", definition.enum_set)
            element.text = "".join(f"{byte:08b}" for byte in octets)[:width]
        elif kind == "hexBinary" and tag.tag_number == 6:
            element.text = tag.tag_data.hex().upper()
        elif (
            kind in ("date", "time")
            and tag.tag_number == {"date": 10, "time": 11}[kind]
            and len(tag.tag_data) == 4
        ):
            parts = list(tag.tag_data)
            if self.cv:
                if kind == "date" and parts[0] != 255:
                    parts[0] += 1900
                element.text = ".".join("*" if part == 255 else str(part) for part in parts)
                return
            if kind == "date":
                if parts[0] == 255:
                    raise ValueError("Unqualified wildcard native date.")
                parts[0] += 1900
            element.text = ".".join(map(str, parts))
        else:
            raise ValueError(f"Unsupported release value or mismatched native tag for {kind}.")


def decode_value(tags, definition: Shape, *, cv=False):
    cursor = NativeValue(tags, cv=cv)
    value = cursor.read(definition)
    if cursor.at != len(tags):
        raise ValueError("Release declaration did not consume the complete native value.")
    return value
