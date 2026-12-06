"""Local files for the native-to-CAF engineering workflow."""

import asyncio
import os
from pathlib import Path
from tempfile import mkstemp
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import Response

from .application_store import read_private
from .caf import MAX_ARCHIVE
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


def local_arguments(parser, *, require_output=True):
    for name in LIMITS:
        parser.add_argument("--" + name, type=Path, required=name not in ("static", "dynamic"))
    parser.add_argument("--output", type=Path, required=require_output)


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


async def upload_sources(
    application: Annotated[UploadFile, File()],
    release: Annotated[UploadFile, File()],
    catalog: Annotated[UploadFile, File()],
    static: Annotated[UploadFile | None, File()] = None,
    dynamic: Annotated[UploadFile | None, File()] = None,
):
    files = dict(
        application=application, release=release, catalog=catalog, static=static, dynamic=dynamic
    )
    sources = {}
    for key, upload in files.items():
        if upload is not None:
            value = await upload.read(LIMITS[key] + 1)
            if not 0 < len(value) <= LIMITS[key]:
                raise ValueError(f"The {key} file is empty or exceeds its size limit.")
            sources[key] = value
    return sources


def native_caf_router():
    from .native_caf_compile import compile_copy

    router = APIRouter(prefix="/api/caf/native-files")

    @router.post("/compile")
    async def compile_native(
        sources: Annotated[dict, Depends(upload_sources)],
        edited: Annotated[UploadFile, File()],
        review_sha256: Annotated[
            str | None, Form(min_length=64, max_length=64, pattern="^[0-9a-f]{64}$")
        ] = None,
    ):
        value = await edited.read(MAX_ARCHIVE + 1)
        if not 0 < len(value) <= MAX_ARCHIVE:
            raise ValueError("The edited CAF is empty or exceeds its size limit.")
        data, report = await asyncio.to_thread(compile_copy, **sources, edited=value)
        if review_sha256 is None:
            return report
        if review_sha256 != report["review_sha256"]:
            raise ValueError(
                "Native source, edited CAF or proposal changed. Review the current files again."
            )
        ext = "moz" if report["encoding"] == "gzip-moi-v2" else "moi"
        return Response(
            data,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": f'attachment; filename="application.{ext}"',
                "X-Review-SHA256": review_sha256,
                "X-Native-Output-SHA256": report["output_sha256"],
            },
        )

    @router.post("/export")
    async def export(sources: Annotated[dict, Depends(upload_sources)]):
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
