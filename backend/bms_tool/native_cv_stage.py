"""Inspect CV background download resources on a pinned, read-only session."""

from bacpypes3.primitivedata import Boolean, CharacterString, Enumerated, Unsigned

from .application_files import MAX_FILE_BYTES
from .moi_identity import seal
from .property_evidence import PropertyEvidence


async def inspect_cv(service, options):
    return await _observe(service, options, None)


async def read_background(service, options, inspection_sha256):
    """Return the existing file as opaque bytes, never as a qualified restore."""
    if not isinstance(inspection_sha256, str) or not inspection_sha256:
        raise ValueError("Supply the original inspection digest.")
    return await _observe(service, options, inspection_sha256)


async def _observe(service, options, expected):
    if options.device == "device,4194303":
        raise ValueError("Select the actual Device instance for CV inspection.")
    async with service.operation(options.operation_id, "CV background file inspection"):
        service.available(options)
        async with service.path._path(options) as session:
            PropertyEvidence.pin(session, options.router)
            device = options.device
            identity, info = await service.identity(session, device)
            if identity["model-name"] != "M4-CVM03050-0" or identity["device"] != device:
                raise ValueError("Expected the selected CVM03050 controller.")

            async def number(obj, pid, kind=Unsigned):
                return int(await service.input_atomic(session, obj, pid, kind))

            async def snapshot():
                files = {}
                for fid in (3, 13):
                    obj = f"file,{fid}"
                    kind = str(await service.input_atomic(session, obj, 43, CharacterString))
                    if kind.lower() != ".moi":
                        raise ValueError("Expected an MOI application file.")
                    read_only = bool(await service.input_atomic(session, obj, 99, Boolean))
                    size = await number(obj, 42)
                    capacity = await number(obj, 3380)
                    if not 0 <= size <= capacity or capacity == 0:
                        raise ValueError("Inconsistent native file size or capacity.")
                    files[str(fid)] = {
                        "size": size,
                        "capacity": capacity,
                        "read_only": read_only,
                        "type": kind,
                    }
                return {
                    "files": files,
                    "format_versions": {
                        "acs": await number(device, 4128),
                        "dmcs": await number(device, 4129),
                    },
                    "background_status": await number(device, 50354, Enumerated),
                    "system_status": await number(device, 112, Enumerated),
                    "vendor_status": await number(device, 847, Enumerated),
                }

            state = await snapshot()

            async def verify():
                if state != await snapshot() or (identity, info) != await service.identity(
                    session, device
                ):
                    raise ValueError("CV identity or background file state changed while reading.")
                service.path._guard(session)

            result = {
                "profile": "cv-background-inspection/1",
                "identity": identity,
                "target": service.target(options),
                **state,
                "field_writes": False,
                "activation_verified": False,
            }
            result["inspection_sha256"] = seal(result)
            if expected is None:
                await verify()
                return result
            if result["inspection_sha256"] != expected:
                raise ValueError("The selected target or inspection changed.")
            file = state["files"]["13"]
            if (
                identity["vendor-identifier"] != 5
                or state["background_status"] != 0
                or state["system_status"] != 0
                or not file["read_only"]
                or not 0 < file["size"] <= MAX_FILE_BYTES
            ):
                raise ValueError("Expected idle status and a nonempty read-only background file.")

            async def read():
                data = await service.files.read(session, 13)
                if len(data) != file["size"]:
                    raise ValueError("Unexpected background file length.")
                await verify()
                return data

            original = await read()
            if original != await read():
                raise ValueError("The two background file reads disagree.")
            return original
