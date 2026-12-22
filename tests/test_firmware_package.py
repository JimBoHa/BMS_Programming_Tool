import hashlib
import io
import json
import sys
import zipfile

import pytest
from bms_tool.__main__ import main
from bms_tool.firmware_package import MAX_METADATA, inspect_package

from .test_moi_parameters import parameters_source
from .test_native_applications import native_link as native_link
from .test_native_firmware_review import capture

META = b"""<Package><Name>Release / Firmware 12.0</Name><Type>ReleaseMode</Type>
<BuildNumber>1.2.3.4</BuildNumber></Package>"""
RELEASE = b"""<ReleaseMode><DatabaseVersion>10.8.0.1</DatabaseVersion>
<AcsVersion>68</AcsVersion><DmcsVersion>65</DmcsVersion></ReleaseMode>"""


def package(members):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        for label, data in members.items():
            archive.writestr(label, data)
    return stream.getvalue()


@pytest.mark.parametrize("wrapped", [True, False])
def test_release_mode_is_not_firmware(tmp_path, wrapped, capsys, monkeypatch):
    raw = package({"meta.xml": META, "release.xml": RELEASE, "example.dll": b"unused"})
    if wrapped:
        raw = package({"mode_FULL.zip": raw})
    path = tmp_path / "firmware.jcpkg"
    path.write_bytes(raw)
    monkeypatch.setattr(sys, "argv", ["bms_tool", "firmware-package", str(path)])
    main()
    result = json.loads(capsys.readouterr().out)
    assert result["eligibility"] == "release-mode-only"
    assert not result["vendor_signature_verified"] and not result["field_transfer_enabled"]
    assert result["firmware_build"] is None and result["package_build"] == "1.2.3.4"
    assert result["format_versions"] == {"acs": 68, "dmcs": 65}
    assert result["sha256"] == hashlib.sha256(raw).hexdigest()
    assert list(tmp_path.iterdir()) == [path] and path.read_bytes() == raw


def test_unknown_type_is_never_accepted(tmp_path):
    path = tmp_path / "boot.zip"
    path.write_bytes(
        package(
            {"meta.xml": META.replace(b"ReleaseMode", b"Other"), "Boot.bin": b"x", "Main.bin": b"y"}
        )
    )
    result = inspect_package(path)
    assert result["eligibility"] == "unrecognized-package"
    assert not result["field_transfer_enabled"] and result["firmware_build"] is None


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"corrupt",
        package({"meta.xml": META}),
        package({"nested.zip": package({"second.zip": b"x"})}),
        package({"meta.xml": META, "META.XML": META, "release.xml": RELEASE}),
        package({"meta.xml": META, "release.xml": RELEASE, "../bad": b"unsafe"}),
        package({"meta.xml": b"<!DOCTYPE Package>" + META, "release.xml": RELEASE}),
        package({"meta.xml": b" " * (MAX_METADATA + 1), "release.xml": RELEASE}),
        package(
            {"meta.xml": META.replace(b"<Name>", b"<Name>x</Name><Name>"), "release.xml": RELEASE}
        ),
        package({"meta.xml": META, "release.xml": RELEASE.replace(b">68<", b">0<")}),
    ],
    ids=[
        "empty",
        "not-zip",
        "missing-release",
        "double-wrapper",
        "duplicate-entry",
        "unsafe-name",
        "doctype",
        "large",
        "duplicate-field",
        "bad-format",
    ],
)
def test_bad_package(tmp_path, raw):
    path = tmp_path / "sample.jcpkg"
    path.write_bytes(raw)
    with pytest.raises(ValueError):
        inspect_package(path)


def device(model="UNLISTED-MODEL"):
    members = {
        "meta.xml": b"<Package><Name>Test</Name><Type>Device</Type><BuildNumber>3.2.1.0</BuildNumber></Package>",
        model + ".xml": f"""<Hardware><FieldController Name="{model}">
        <Name>{model}</Name><CodeNumber>{model}</CodeNumber><DisplayName>Test</DisplayName>
        <DeviceType>FEC</DeviceType><CodeNumberId>7</CodeNumberId><Class>194</Class>
        <ACSVersion>68</ACSVersion><DMCSVersion>65</DMCSVersion>
        <Files><File id="1" limit="10"/><File id="2" limit="20"/></Files>
        </FieldController></Hardware>""".encode(),
        model + ".boot.7.3.2.1.0.bin": b"test boot",
        model + ".main.7.3.2.1.0.bin": b"test main",
    }
    return members


def test_paired_images_and_wrapper_pin(tmp_path):
    raw = package({"content.zip": package(device())})
    path = tmp_path / "controller.jcpkg"
    path.write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    report = inspect_package(path, expected_sha256=digest.upper())
    assert report["model"] == "UNLISTED-MODEL" and report["code_number_id"] == 7
    assert report["images"]["main"]["sha256"] == hashlib.sha256(b"test main").hexdigest()
    assert report["images"]["boot"]["bytes"] == 9 and report["digest_matched"]
    assert report["firmware_build"] == "3.2.1.0" and not report["vendor_signature_verified"]
    assert not report["field_transfer_enabled"]
    with pytest.raises(ValueError, match="independent digest"):
        inspect_package(path, expected_sha256="0" * 64)
    with pytest.raises(ValueError, match="independent package"):
        inspect_package(path, backup=path)


@pytest.mark.parametrize(
    "issue",
    [
        "missing",
        "oversized",
        "empty",
        "unexpected",
        "same",
        "other-model",
        "ambiguous",
        "duplicate",
        "mismatch",
        "wrong-build",
        "wrong-code",
        "external",
        "nested",
    ],
)
def test_device_requires_a_single_consistent_image_pair(tmp_path, issue):
    parts = device()
    _, definition, boot, main = parts
    if issue == "missing":
        del parts[main]
    elif issue == "oversized":
        parts[boot] = b"x" * 11
    elif issue == "empty":
        parts[boot] = b""
    elif issue == "unexpected":
        parts["extra.bin"] = b"unknown"
    elif issue == "same":
        parts[main] = parts[boot]
    elif issue == "other-model":
        parts[definition] = parts[definition].replace(b"UNLISTED", b"UNKNOWN")
    elif issue == "ambiguous":
        parts[definition] = parts[definition].replace(
            b"</Files>", b'<File id="1" limit="90" /></Files>'
        )
    elif issue == "duplicate":
        parts[definition] = parts[definition].replace(b"</Class>", b"</Class><Class>194</Class>")
    elif issue == "mismatch":
        parts[definition] = parts[definition].replace(b"Test", b"Unrelated")
    elif issue == "wrong-build":
        parts[main.replace("3.2", "4.2")] = parts.pop(main)
    elif issue == "wrong-code":
        parts[main.replace(".7.", ".8.")] = parts.pop(main)
    elif issue == "external":
        parts[definition] = b"<!DOCTYPE Hardware>" + parts[definition]
    elif issue == "nested":
        parts["dir/" + main] = parts.pop(main)
    path = tmp_path / "sample.zip"
    path.write_bytes(package(parts))
    with pytest.raises(ValueError):
        inspect_package(path)


async def test_offline_pairing(native_link, tmp_path, capsys, monkeypatch):
    peer, *_ = native_link
    peer.metadata["firmware-revision"] = "2.0.0.1"
    peer.files = dict(zip((3, 11, 12), parameters_source(cid=194, versions=(67, 65)), strict=True))
    backup = tmp_path / "before.zip"
    backup.write_bytes(await capture(native_link, "capture-prior"))
    events = peer.events.copy()
    path = tmp_path / "sample.zip"
    path.write_bytes(package(device()))
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "bms_tool",
            "firmware-package",
            str(path),
            "--expected-sha256",
            digest,
            "--backup",
            str(backup),
        ],
    )
    main()
    report = json.loads(capsys.readouterr().out)
    pair = report["upgrade_review"]
    assert pair["format_change"] and pair["application_reload_required"]
    assert pair["source"]["archive_sha256"] == hashlib.sha256(backup.read_bytes()).hexdigest()
    assert not pair["live_identity_verified"] and not pair["converted_application_verified"]
    assert not report["field_transfer_enabled"] and not pair["recovery_tested"]
    assert pair["device"] == pair["target"]["device"]
    for bad in [
        device("OTHER"),
        {
            k.replace("3.2.1.0", "1.2.1.0"): v.replace(b"3.2.1.0", b"1.2.1.0")
            for k, v in device().items()
        },
        {k: v.replace(b">68<", b">66<") for k, v in device().items()},
    ]:
        path.write_bytes(package(bad))
        with pytest.raises(ValueError):
            inspect_package(
                path, expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest(), backup=backup
            )
    assert events == peer.events


def example_caf(acs="68", name="Authored controller", extra=False):
    from .test_caf_native_correlation import caf_source

    rows = [("controller", 194, 5136)] + [
        (f"controller/module-{j}", 200 + j, 40 + j) for j in range(5)
    ]
    if extra:
        rows.append(("controller/new", 300, 42))
    source = caf_source(rows=rows, root_class=194, name=name)
    xml = source.xml.replace(
        b"</object>",
        f"""<property id="4128"><data><unsignedByte>{acs}</unsignedByte></data></property>
     <property id="4129"><data><unsignedByte>65</unsignedByte></data></property></object>""".encode(),
        1,
    )
    return package({"test.xml": xml})


async def test_caf_reload_identity_and_format(native_link, tmp_path, monkeypatch, capsys):
    peer, *_ = native_link
    peer.metadata["firmware-revision"] = "2.0.0.1"
    peer.files = dict(zip((3, 11, 12), parameters_source(cid=194, versions=(67, 65)), strict=True))
    backup = tmp_path / "before.zip"
    backup.write_bytes(await capture(native_link, "capture-prior"))
    path = tmp_path / "sample.zip"
    path.write_bytes(package(device()))
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    caf = tmp_path / "draft.caf"
    caf.write_bytes(example_caf())
    args = dict(expected_sha256=digest, backup=backup, caf=caf)
    result = inspect_package(path, **args)["upgrade_review"]
    assert not result["reload_caf"]["review_required"]
    assert not result["converted_application_verified"]
    assert result["reload_caf"]["format_matches_package"]
    assert not result["reload_caf"]["full_program_match_verified"]
    caf.write_bytes(example_caf(acs="67"))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "bms_tool",
            "firmware-package",
            str(path),
            "--backup",
            str(backup),
            "--expected-sha256",
            digest,
            "--caf",
            str(caf),
        ],
    )
    with pytest.raises(SystemExit) as ex:
        main()
    assert ex.value.code == 1
    assert not json.loads(capsys.readouterr().out)["upgrade_review"]["reload_caf"][
        "format_matches_package"
    ]
    caf.write_bytes(example_caf(extra=True))
    assert inspect_package(path, **args)["upgrade_review"]["reload_caf"]["review_required"]
    for invalid in (example_caf(acs="0"), example_caf(name="Wrong name")):
        caf.write_bytes(invalid)
        with pytest.raises(ValueError):
            inspect_package(path, **args)
    with pytest.raises(ValueError, match="requires a controller backup"):
        inspect_package(path, caf=caf)
