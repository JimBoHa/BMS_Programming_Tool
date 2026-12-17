"""Make an offline engineering CAF from a framed native application and its release schema."""

from io import BytesIO
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .caf import MAX_XML, NS, CafArchive
from .moi_identity import MoiIdentity, sha
from .native_caf_schema import ReleaseSchema
from .native_caf_values import decode_value
from .native_inputs import record_instance

FOOTER_FIELDS = {3383, 3384, 3926, 3927, 6001}


def engineering_records(app, *, cv=False):
    """Join the separate root-drawing table to its exact Control Sequence owner."""
    metadata = app.reader.metadata_records
    footer_owner = None
    if metadata:
        if len(metadata) != 1:
            raise ValueError("Unsupported additional native metadata records.")
        footer = metadata[0]
        owners = [
            r
            for r in app.records
            if r["class_id"] == 575 and record_instance(app, r) == record_instance(app, footer)
        ]
        if (
            footer["class_id"] != 127
            or (not cv and footer["offset"] != app.records[-1]["offset"])
            or len(owners) != 1
            or not {3383, 3384} <= footer["properties"].keys() <= FOOTER_FIELDS
            or footer["properties"].keys() & owners[0]["properties"].keys()
        ):
            raise ValueError("Native drawing footer has no unambiguous sequence owner.")
        footer_owner = owners[0]["offset"]
    for rec in app.records:
        if metadata and rec["offset"] == metadata[0]["offset"]:
            continue
        props = rec["properties"]
        if rec["offset"] == footer_owner:
            props = {**props, **metadata[0]["properties"]}
        yield rec, props


def export_caf(application, release, catalog, *, cv=False):
    app = MoiIdentity(application)
    if cv:
        schema = ReleaseSchema(release, catalog, cv=True)
        if (
            app.reader.errors
            or app.summary()["format_versions"] != schema.format_versions
            or app.root["class_id"] != 194
            or app.summary()["model"] != "M4-CVM03050-0"
        ):
            raise ValueError(
                "Expected a completely indexed CVM03050 application with matching ACS/DMCS."
            )
    elif app.reader.errors or app.summary()["format_versions"] != {"acs": 62, "dmcs": 62}:
        raise ValueError("A completely indexed native ACS/DMCS 62/62 application is required.")
    else:
        schema = ReleaseSchema(release, catalog)
    root = Element("objects", xmlns=NS)
    count = 0
    for rec, props in engineering_records(app, cv=cv):
        cid = rec["class_id"]
        if cid not in schema.classes:
            raise ValueError(f"The supplied release has no native class {cid}.")
        ref = app.reader.scalar(rec, 32527)
        obj = SubElement(
            root,
            "object",
            classid=str(cid),
            classVersion=schema.classes[cid].get("classVersion"),
            objectid=str(record_instance(app, rec)),
            ref=ref,
        )
        for pid, prop in props.items():
            field = SubElement(obj, "property", id=str(pid))
            try:
                SubElement(field, "data").append(
                    decode_value(prop["tags"], schema.property(cid, pid), cv=cv)
                )
            except (ValueError, UnicodeError) as exc:
                raise ValueError(f"Class {cid}, property {pid}: {exc}") from exc
        count += len(props)
    xml = tostring(root, encoding="utf-8").replace(b"\r", b"&#13;")
    if len(xml) > MAX_XML:
        raise ValueError("Reconstructed CAF XML exceeds the file limit.")
    buffer = BytesIO()
    with ZipFile(buffer, "w") as z:
        z.writestr(ZipInfo("application.caf.xml"), xml, compress_type=ZIP_DEFLATED)
    result = buffer.getvalue()
    reopened = CafArchive(result)
    if set(reopened.objects) != set(app.reader.records):
        raise ValueError("Reopened CAF object identities differ from the native source.")
    return result, {
        "source_sha256": sha(application),
        "caf_sha256": reopened.hash,
        "release_sha256": sha(release),
        "catalog_sha256": sha(catalog),
        "database_version": schema.database,
        "objects": len(reopened.objects),
        "properties": count,
        "field_writes": False,
    }
