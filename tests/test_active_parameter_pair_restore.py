import pytest
from bacpypes3.primitivedata import CharacterString, Unsigned
from bms_tool.moi_identity import MoiIdentity, sha
from bms_tool.moi_parameters import ParameterApplication
from bms_tool.native_parameter_qualification import qualify_parameter_additions
from bms_tool.native_snapshot_restore import records, value_bytes

from .test_controller_application import encoded
from .test_native_occupancy_default import files
from .test_occupancy_retained_descriptions import snapshot
from .test_occupancy_saved_output_restore import mask_row
from .test_superseded_inline_description import fixture


@pytest.mark.parametrize("label", ["", "Reheat in °F"])
def test_standalone_multistate_description_remains_editable(label):
    program, static, dynamic, entry = fixture(kind=19, cid=528, external=19)
    inline = entry(0x4F, encoded(CharacterString(label)))
    compiled, report = ParameterApplication(program, static + inline, dynamic).compile()
    assert qualify_parameter_additions(compiled, report)["qualified_fields"] == 1
    image = MoiIdentity(compiled)
    record = records(image)[(528 << 22) | 83]
    assert image.reader.scalar(record, 28) == label
    assert not report["retained_runtime_parameters"]


@pytest.mark.parametrize("error", ["owner", "unsigned", "two-values", "different-release"])
def test_standalone_description_requires_qualified_owner_and_one_typed_value(error):
    external = 2 if error == "owner" else 19
    program, static, dynamic, entry = fixture(kind=external, cid=528, external=external)
    if error == "different-release":
        assert b"\x0a\x10\x20\x2e\x21\x3e" in program
        program = program.replace(b"\x0a\x10\x20\x2e\x21\x3e", b"\x0a\x10\x20\x2e\x21\x3c")
    value = encoded(Unsigned(7)) if error == "unsigned" else encoded(CharacterString("Test"))
    if error == "two-values":
        value += value
    with pytest.raises(ValueError, match="character string|unqualified|Unqualified|Multi-state"):
        compiled, report = ParameterApplication(
            program, static + entry(0x4F, value), dynamic
        ).compile()
        qualify_parameter_additions(compiled, report)


@pytest.mark.parametrize("cid", [526, 527])
@pytest.mark.parametrize("active_mask", [bytes.fromhex("8001"), bytes.fromhex("0000")])
def test_complete_program_uses_both_active_records_and_keeps_their_history(cid, active_mask):
    source = snapshot(cid=cid)[3]
    _, _, _, entry = fixture(cid=cid)
    inactive_text = entry(0x0F, encoded(CharacterString("Old")))
    active_text = entry(0x4F, encoded(CharacterString("Active")))
    inactive_mask = mask_row(0x0F, bytes.fromhex("2002"))
    settings = files()
    static = (
        settings[11] + inactive_mask + mask_row(0x4F, active_mask) + inactive_text + active_text
    )
    app, report = ParameterApplication(source, static, settings[12]).compile()
    assert qualify_parameter_additions(app, report)["qualified_fields"] == 2
    restored = MoiIdentity(app)
    before = MoiIdentity(source)
    assert list(records(restored)) == list(records(before))
    text_record = records(restored)[(cid << 22) | 83]
    mask_record = records(restored)[(251 << 22) | 34]
    assert restored.reader.scalar(text_record, 28) == "Active"
    assert value_bytes(restored, mask_record, 721) == bytes.fromhex("8300") + active_mask + bytes(
        [0x2F]
    )
    assert report["static_sha256"] == sha(static)
    assert {r["directory_sha256"] for r in report["retained_runtime_parameters"]} == {
        sha(inactive_mask),
        sha(inactive_text),
    }
    changed = dict(report, retained_runtime_parameters=[])
    with pytest.raises(ValueError, match="Unqualified omitted"):
        qualify_parameter_additions(app, changed)
    report["retained_runtime_parameters"][0]["active_value_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="differs from the verified active"):
        qualify_parameter_additions(app, report)


@pytest.mark.parametrize("kind", ["one", "orphan", "third", "different", "padding", "datatype"])
def test_generic_program_rebuild_refuses_unverified_mask_pairs(kind):
    source = snapshot()[3]
    old = mask_row(0x0F)
    new = mask_row(0x4F)
    patterns = {
        "one": new,
        "orphan": old,
        "third": old + new + new,
        "different": old + mask_row(0x4F, cid=241),
        "padding": old + mask_row(0x4F, payload=bytes.fromhex("1e830000011f01")),
        "datatype": old + mask_row(0x4F, datatype=7),
    }
    settings = files()
    with pytest.raises(ValueError, match="inline|record|selector|mask|datatype"):
        ParameterApplication(source, settings[11] + patterns[kind], settings[12]).compile()
