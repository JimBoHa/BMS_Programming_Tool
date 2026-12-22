"""Read-only Boot/Main backup verification through the connected native adapter."""

from .application_files import MAX_FILE_BYTES
from .firmware_package import inspect_package
from .moi_identity import sha
from .native_applications import NativeCapture
from .native_backup_import import MAX_ARCHIVE
from .native_firmware_review import _read, _review
from .property_evidence import PropertyEvidence


def _bind(options, package, digest, backup):
    if not digest:
        raise ValueError("An independent package SHA-256 is required.")
    report = inspect_package(package, expected_sha256=digest)
    if report["eligibility"] != "device-images-inspected":
        raise ValueError("Use a Device package for backup image comparison.")
    saved, evidence, _, (app, _) = _review(_read(backup, MAX_ARCHIVE))
    pinned = options.model_dump(exclude={"operation_id"})
    identity = evidence["identity"]
    if (
        pinned != evidence["target"]
        or identity["vendor-identifier"] != 5
        or saved["model"] != report["model"]
        or identity["model-name"] != report["model"]
        or app.root["class_id"] != report["root_class"]
        or report["format_versions"] != saved["format_versions"]
        or report["firmware_build"] != saved["firmware"]
    ):
        raise ValueError("Specify the exact target and its post-upgrade native backup.")
    if any(v["bytes"] > MAX_FILE_BYTES for v in report["images"].values()):
        raise ValueError("Firmware image exceeds the bounded BACnet reader.")
    return report, saved, identity


async def _state(native, session, options, identity):
    native.available(options)
    if native.has_pending() or session.get("ignored_router_packets"):
        raise ValueError("Unresolved transfer or unexpected router traffic.")
    actual, _ = await native.identity(session, options.device)
    if actual != identity:
        raise ValueError("Live identity differs from post-upgrade evidence.")
    state = {}
    for key in (
        "system-status",
        "backup-and-restore-state",
        "database-revision",
        "time-of-device-restart",
    ):
        raw = await native.path._read(session, options.device, key)
        state[key] = str(raw) if key == "time-of-device-restart" else int(raw)
    if state["system-status"] or state["backup-and-restore-state"]:
        raise ValueError("Controller is not operational and idle.")
    return state


async def _file(native, session, role, image):
    obj = f"file,{image['file_id']}"
    read = native.path._read
    name = str(await read(session, obj, "object-name"))
    if (
        name.split("/")[-1] != f"Backup_{role.title()}"
        or str(await read(session, obj, "file-type")) != ".bin"
        or str(await read(session, obj, "file-access-method")) != "stream-access"
        or int(await read(session, obj, "read-only")) != 1
        or int(await read(session, obj, "file-size")) != image["bytes"]
    ):
        raise ValueError(f"{role} backup metadata differs or backup unavailable.")
    return name


async def verify_backup_images(native, *, package, expected_sha256, backup, **target):
    """Read both Files on a separately selected station without entering backup mode.

    The archive cannot choose the endpoint. There are no File writes, activation,
    device reinitialization, backup/restore state changes or automatic retries.
    """
    options = NativeCapture(**target)
    report, saved, identity = _bind(options, package, expected_sha256, backup)
    async with native.operation(options.operation_id, "firmware-backup-verification"):
        native.available(options)
        async with native.path._path(options) as session:
            PropertyEvidence.pin(session, options.router)
            state = await _state(native, session, options, identity)
            apdu = int(await native.path._read(session, options.device, "max-apdu-length-accepted"))
            chunk = min(apdu - 64, 384)
            if (
                apdu > 65535
                or chunk < 64
                or any(item["bytes"] > 8191 * chunk for item in report["images"].values())
            ):
                raise ValueError("Image or APDU outside supported readback limits.")
            metadata = {}
            for role, image in report["images"].items():
                metadata[role] = await _file(native, session, role, image)
            matches = {}
            for role, image in report["images"].items():
                native.phase(f"reading {role} backup")
                data = await native.files.read(session, image["file_id"], chunk=chunk)
                if len(data) != image["bytes"] or sha(data) != image["sha256"]:
                    raise ValueError(f"{role} backup bytes differ from package.")
                if metadata[role] != await _file(
                    native, session, role, image
                ) or state != await _state(native, session, options, identity):
                    raise ValueError("Controller or backup metadata changed during readback.")
                matches[role] = {
                    "bytes": len(data),
                    "sha256": sha(data),
                    "file_id": image["file_id"],
                }
            native.path._guard(session)
            if session.get("ignored_router_packets"):
                raise ValueError("Unexpected router traffic during firmware readback.")
    return {
        "profile": "native-firmware-backup-readback/1",
        "identity": identity,
        "target": options.model_dump(exclude={"operation_id"}),
        "state": state,
        "package_sha256": report["sha256"],
        "archive_sha256": saved["archive_sha256"],
        "matched_backup_files": matches,
        "active_flash_verified": False,
        "restart_verified": False,
        "field_transfer_enabled": False,
        "vendor_signature_verified": False,
    }
