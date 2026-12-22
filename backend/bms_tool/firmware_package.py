"""Inspect JCI package metadata without installing, executing or extracting members."""

import hashlib
import re
import stat
import tempfile
import zipfile
import zlib
from contextlib import contextmanager
from xml.etree.ElementTree import ParseError

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from .firmware_caf import inspect_reload
from .firmware_transition import build_number
from .native_backup_import import MAX_ARCHIVE
from .native_firmware_review import _read, _review

MAX_CONTAINER = 512 * 1024 * 1024
MAX_METADATA = 128 * 1024
MAX_MEMBERS = 2048


def _members(archive):
    entries = archive.infolist()
    if (
        not 1 <= len(entries) <= MAX_MEMBERS
        or sum(v.file_size for v in entries) > 4 * MAX_CONTAINER
    ):
        raise ValueError("Package inventory exceeds the inspection limits.")
    result = {}
    for info in entries:
        name = info.filename
        key = name.casefold()
        if (
            key in result
            or info.orig_filename != name
            or len(name) > 512
            or "\\" in name
            or ":" in name
            or any(k in ("", ".", "..") for k in name.removesuffix("/").split("/"))
            or any(ord(c) < 32 for c in name)
            or info.flag_bits & 1
            or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG, stat.S_IFDIR)
            or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
        ):
            raise ValueError("Ambiguous, encrypted or unsupported package entry.")
        result[key] = info
    return result


@contextmanager
def _container(stream):
    with zipfile.ZipFile(stream) as outer:
        members = _members(outer)
        if "meta.xml" in members:
            yield outer, members
            return
        if len(members) != 1:
            raise ValueError("Expected package metadata or one wrapped package.")
        name, info = next(iter(members.items()))
        if not name.endswith(".zip") or info.file_size > MAX_CONTAINER:
            raise ValueError("Unsupported or oversized package wrapper.")
        with tempfile.TemporaryFile() as nested, outer.open(info) as src:
            while chunk := src.read(1024 * 1024):
                if nested.tell() + len(chunk) > MAX_CONTAINER:
                    raise ValueError("Oversized nested package.")
                nested.write(chunk)
            nested.seek(0)
            with zipfile.ZipFile(nested) as package:
                yield package, _members(package)


def _metadata(archive, members, name, root):
    info = members.get(name)
    if not info or not 0 < info.file_size <= MAX_METADATA:
        raise ValueError("Missing or oversized package metadata.")
    data = archive.read(info)
    node = ElementTree.fromstring(data, forbid_dtd=True)
    if node.tag != root:
        raise ValueError("Unsupported package metadata root.")
    fields = {}
    for item in node:
        if item.tag in fields or len(item):
            raise ValueError("Ambiguous package metadata.")
        fields[item.tag] = (item.text or "").strip()
    return fields


def _required(fields, key):
    value = fields.get(key, "")
    if not 0 < len(value) <= 256 or not value.isprintable():
        raise ValueError(f"Missing or invalid {key} in package metadata.")
    return value


def _one(root, tag):
    children = root.findall(tag)
    if len(children) != 1:
        raise ValueError(f"Expected exactly one {tag} in the device definition.")
    return children[0]


def _field(root, tag):
    child = _one(root, tag)
    if len(child):
        raise ValueError("Ambiguous hardware property.")
    return _required({tag: (child.text or "").strip()}, tag)


def _integer(value, maximum=65535):
    if not re.fullmatch(r"[1-9][0-9]{0,8}", value) or int(value) > maximum:
        raise ValueError("Invalid device package number.")
    return int(value)


def _device(archive, entries, report):
    # Single-model FEC packages only. Never infer image roles by size or order.
    definitions = [
        v
        for name, v in entries.items()
        if name.endswith(".xml") and name not in ("meta.xml", "primitives.xml", "licenses.xml")
    ]
    if len(definitions) != 1 or not 0 < definitions[0].file_size <= MAX_METADATA:
        raise ValueError("Expected one bounded hardware definition.")
    root = ElementTree.fromstring(archive.read(definitions[0]), forbid_dtd=True)
    node = _one(root, "FieldController")
    model = _field(node, "CodeNumber")
    if (
        root.tag != "Hardware"
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,96}", model)
        or definitions[0].filename != model + ".xml"
        or _field(node, "Name") != model
        or node.get("Name") != model
        or _field(node, "DisplayName") != report["name"]
        or _field(node, "DeviceType") != "FEC"
    ):
        raise ValueError("Inconsistent or unsupported controller definition.")
    code = _integer(_field(node, "CodeNumberId"))
    build = report["package_build"]
    files = {}
    for f in _one(node, "Files"):
        number = _integer(f.get("id", ""))
        if f.tag != "File" or number in files:
            raise ValueError("Ambiguous hardware File table.")
        files[number] = f
    images = {}
    allowed = {"meta.xml", "licenses.xml", "primitives.xml", definitions[0].filename.casefold()}
    for number, role in ((1, "boot"), (2, "main")):
        name = f"{model}.{role}.{code}.{build}.bin"
        info = entries.get(name.casefold())
        if number not in files or not info or info.filename != name:
            raise ValueError("Missing or mismatched boot/main image.")
        limit = _integer(files[number].get("limit", ""), 64 * 1024 * 1024)
        if not 0 < info.file_size <= limit:
            raise ValueError("Image exceeds File limit or is empty.")
        with archive.open(info) as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        images[role] = {
            "file_id": number,
            "name": name,
            "bytes": info.file_size,
            "limit": limit,
            "sha256": digest,
        }
        allowed.add(name.casefold())
    if entries.keys() - allowed or images["boot"]["sha256"] == images["main"]["sha256"]:
        raise ValueError("Unexpected members or identical device images.")
    return dict(
        eligibility="device-images-inspected",
        firmware_build=build,
        model=model,
        code_number_id=code,
        root_class=_integer(_field(node, "Class")),
        format_versions={
            "acs": _integer(_field(node, "ACSVersion")),
            "dmcs": _integer(_field(node, "DMCSVersion")),
        },
        images=images,
    )


def _pair(report, backup, caf):
    if report["eligibility"] != "device-images-inspected":
        raise ValueError("A controller requires a Device package with both images.")
    saved, evidence, _, (app, _) = _review(_read(backup, MAX_ARCHIVE))
    ident = evidence["identity"]
    if (
        ident["vendor-identifier"] != 5
        or ident["model-name"] != report["model"]
        or saved["model"] != report["model"]
        or app.root["class_id"] != report["root_class"]
    ):
        raise ValueError("Controller vendor, model or root class differs from package.")
    if build_number(saved["firmware"]) >= build_number(report["firmware_build"]):
        raise ValueError("Select a newer firmware build for upgrade review.")
    current = saved["format_versions"]
    target = report["format_versions"]
    if any(current[k] > target[k] for k in current):
        raise ValueError("Package application formats precede the captured controller.")
    return {
        "reload_caf": inspect_reload(caf, app, evidence, target) if caf is not None else None,
        "source": saved,
        "device": ident["device"],
        "name": ident["object-name"],
        "target": evidence["target"],
        "format_change": current != target,
        "application_reload_required": True,
        "converted_application_verified": False,
        "live_identity_verified": False,
        "recovery_tested": False,
    }


def _inspect(stream):
    with _container(stream) as (archive, entries):
        meta = _metadata(archive, entries, "meta.xml", "Package")
        kind = _required(meta, "Type")
        build = _required(meta, "BuildNumber")
        build_number(build)
        report = {
            "profile": "native-package-inspection/1",
            "name": _required(meta, "Name"),
            "package_type": kind,
            "package_build": build,
            "members": len(entries),
            "field_transfer_enabled": False,
            "vendor_signature_verified": False,
            "controller_queries": False,
            "firmware_build": None,
            "eligibility": "unrecognized-package",
        }
        if kind == "Device":
            report.update(_device(archive, entries, report))
        elif kind == "ReleaseMode":
            release = _metadata(archive, entries, "release.xml", "ReleaseMode")
            database = _required(release, "DatabaseVersion")
            build_number(database)
            versions = {}
            for field, key in (("AcsVersion", "acs"), ("DmcsVersion", "dmcs")):
                number = _required(release, field)
                if not number.isascii() or not number.isdecimal() or not 1 <= int(number) <= 65535:
                    raise ValueError("Invalid release format number.")
                versions[key] = int(number)
            report.update(
                eligibility="release-mode-only", database_version=database, format_versions=versions
            )
        return report


def inspect_package(path, *, expected_sha256=None, backup=None, caf=None):
    if caf is not None and backup is None:
        raise ValueError("CAF comparison requires a controller backup.")
    with path.open("rb") as stream:
        if not 0 < stream.seek(0, 2) <= MAX_CONTAINER:
            raise ValueError("Empty or oversized package.")
        stream.seek(0)
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if expected_sha256 is not None and digest != expected_sha256.lower():
            raise ValueError("Package SHA-256 differs from the independent digest.")
        if backup is not None and expected_sha256 is None:
            raise ValueError("Pairing a backup requires an independent package SHA-256.")
        stream.seek(0)
        try:
            report = _inspect(stream)
        except (
            zipfile.BadZipFile,
            EOFError,
            zlib.error,
            ParseError,
            DefusedXmlException,
            NotImplementedError,
            OverflowError,
        ) as exc:
            raise ValueError("Unreadable package container or metadata.") from exc
        stream.seek(0)
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError("Package changed while it was being inspected.")
        report.update(sha256=digest, digest_matched=expected_sha256 is not None)
        if backup is not None:
            report["upgrade_review"] = _pair(report, backup, caf)
        return report
