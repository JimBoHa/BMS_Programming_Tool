"""Inspect CV background download resources on a pinned, read-only session."""

from bacpypes3.primitivedata import Boolean, CharacterString, Enumerated, Unsigned

from .moi_identity import seal
from .property_evidence import PropertyEvidence


async def inspect_cv(service, options):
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
            return result
