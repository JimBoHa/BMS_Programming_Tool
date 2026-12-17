"""Resolve the value declarations in a locally supplied controller release package."""

from dataclasses import dataclass
from io import BytesIO
from xml.etree.ElementTree import ParseError

from defusedxml import ElementTree as SafeXML
from defusedxml.common import DefusedXmlException

MAX_CATALOG = 4 * 1024 * 1024
MAX_RELEASE = 32 * 1024


def xml_source(data, limit, root):
    if not 0 < len(data) <= limit:
        raise ValueError("Release XML is empty or exceeds its size limit.")
    try:
        parser = SafeXML.iterparse(BytesIO(data), events=("start", "end"), forbid_dtd=True)
        depth = count = 0
        for event, _ in parser:
            if event == "start":
                count += 1
                depth += 1
                if depth > 64 or count > 125000:
                    raise ValueError("Controller release XML exceeds its structural limit.")
            else:
                depth -= 1
        node = parser.root
    except (DefusedXmlException, ParseError) as exc:
        raise ValueError("Invalid controller release XML.") from exc
    if node.tag != root:
        raise ValueError(f"Expected a {root} document from the controller release package.")
    return node


@dataclass(frozen=True)
class Shape:
    kind: str
    fields: tuple = ()
    enum_set: str = ""
    bit_width: int | None = None


def shape(node, depth=0):
    if node is None or depth > 16 or not node.get("type"):
        raise ValueError("Incomplete or excessively nested release value definition.")
    kind = node.get("type")
    if kind in ("array", "listof"):
        return Shape(kind, (shape(node.find(f"uniqueProp/{kind}Prop"), depth + 1),))
    if kind == "struct":
        fields = node.findall("uniqueProp/structProp/structElementProp")
        if not 1 <= len(fields) <= 128:
            raise ValueError("Empty or excessive structure in the release catalog.")
        return Shape(kind, tuple(shape(field, depth + 1) for field in fields))
    if kind == "bits":
        bits = node.find("uniqueProp/bitsProp")
        if bits is not None:
            size = bits.get("size")
            if size is not None and (
                not size.isascii()
                or not size.isdecimal()
                or len(size) > 5
                or not 1 <= int(size) <= 65535
            ):
                raise ValueError("Invalid bit string width in release declaration.")
            return Shape(kind, enum_set=bits.get("set", ""), bit_width=int(size) if size else None)
    if kind == "enum":
        enum = node.find("uniqueProp/enumProp")
        return Shape(kind, enum_set=enum.get("set", "") if enum is not None else "")
    return Shape(kind)


class ReleaseSchema:
    def __init__(self, release, catalog, *, cv=False):
        mode = xml_source(release, MAX_RELEASE, "ReleaseMode")
        self.database = mode.findtext("DatabaseVersion", "")
        pair = tuple(mode.findtext(k) for k in ("AcsVersion", "DmcsVersion"))
        if cv:
            releases = {("67", "65"): "10.7.1.13", ("66", "65"): "10.6.1.392"}
            if pair not in releases or self.database != releases[pair]:
                raise ValueError("Expected the matching CV 67/65 or 66/65 release.")
            self.format_versions = {"acs": int(pair[0]), "dmcs": int(pair[1])}
        else:
            if pair != ("62", "62"):
                raise ValueError("This native CAF conversion supports ACS/DMCS 62/62.")
            if self.database.split(".")[:2] != ["10", "2"]:
                raise ValueError("Native format 62/62 requires a Release Mode 10.2 catalog.")
        root = xml_source(catalog, MAX_CATALOG, "objectClasses")
        self.classes = {}
        self.properties = {}
        self.resolved = {}
        for cls in root.findall("objectClass"):
            cid = int(cls.get("id", "-1"))
            if not 0 <= cid <= 1023 or cid in self.classes or not cls.get("classVersion"):
                raise ValueError("Missing or ambiguous class in the release catalog.")
            self.classes[cid] = cls
            for prop in cls.findall("propertyDefns/property"):
                key = (cid, int(prop.get("id", "-1")))
                if key[1] < 0 or key in self.properties:
                    raise ValueError("Missing or duplicate release property.")
                self.properties[key] = prop

    def property(self, cid, pid):
        key = (cid, pid)
        if key not in self.resolved:
            parent = cid
            seen = set()
            while parent in self.classes and parent not in seen:
                if (parent, pid) in self.properties:
                    self.resolved[key] = shape(self.properties[parent, pid])
                    break
                seen.add(parent)
                parent = int(self.classes[parent].get("superClassid", "-1"))
            else:
                raise ValueError(f"No release declaration for class {cid}, property {pid}.")
        return self.resolved[key]
