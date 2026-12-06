"""Local files for the native-to-CAF engineering workflow."""

import asyncio
import os
from pathlib import Path
from tempfile import mkstemp
from typing import Annotated

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import Response

from .application_store import read_private
from .file_access import sync_directory
from .moi_application import MAX_SOURCE
from .moi_identity import sha
from .native_caf_export import export_caf
from .native_caf_schema import MAX_CATALOG, MAX_RELEASE
from .native_snapshot_restore import merged

LIMITS = {
    "application": MAX_SOURCE,
    "release": MAX_RELEASE,
    "catalog": MAX_CATALOG,
    "static": MAX_SOURCE,
    "dynamic": MAX_SOURCE,
}


def effective_source(application, static, dynamic):
    if (static is None) != (dynamic is None):
        raise ValueError(
            "Supply the static and dynamic parameter files together from the same capture."
        )
    if static is None:
        return application
    return merged({3: application, 11: static, 12: dynamic})[0]


def convert(application, release, catalog, static=None, dynamic=None):
    effective = effective_source(application, static, dynamic)
    result, report = export_caf(effective, release, catalog)
    inputs = dict(
        application=application, release=release, catalog=catalog, static=static, dynamic=dynamic
    )
    return result, {
        **report,
        "input_sha256": {k: sha(v) for k, v in inputs.items() if v is not None},
        "saved_parameters_included": static is not None,
    }


def local_arguments(parser):
    for name in LIMITS:
        parser.add_argument("--" + name, type=Path, required=name not in ("static", "dynamic"))
    parser.add_argument("--output", type=Path, required=True)


def local_inputs(args):
    return {
        k: read_private(getattr(args, k), size)
        for k, size in LIMITS.items()
        if getattr(args, k) is not None
    }


def save_new(path, data):
    """Publish a complete local copy without replacing an input or another operator's result."""
    fd, name = mkstemp(dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
        sync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def native_caf_router():
    router = APIRouter(prefix="/api/caf/native-files")

    @router.post("/export")
    async def export(
        application: Annotated[UploadFile, File()],
        release: Annotated[UploadFile, File()],
        catalog: Annotated[UploadFile, File()],
        static: Annotated[UploadFile | None, File()] = None,
        dynamic: Annotated[UploadFile | None, File()] = None,
    ):
        inputs = dict(
            application=application,
            release=release,
            catalog=catalog,
            static=static,
            dynamic=dynamic,
        )
        sources = {}
        for key, upload in inputs.items():
            if upload is not None:
                value = await upload.read(LIMITS[key] + 1)
                if not 0 < len(value) <= LIMITS[key]:
                    raise ValueError(f"The {key} file is empty or exceeds its size limit.")
                sources[key] = value
        data, report = await asyncio.to_thread(convert, **sources)
        return Response(
            data,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": 'attachment; filename="application.caf"',
                "X-CAF-SHA256": report["caf_sha256"],
                **{f"X-Input-{key}-SHA256": value for key, value in report["input_sha256"].items()},
            },
        )

    return router
