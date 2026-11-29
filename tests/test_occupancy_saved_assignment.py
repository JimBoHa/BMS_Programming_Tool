import struct

import pytest
from bacpypes3.primitivedata import CharacterString, ObjectIdentifier, Unsigned
from bms_tool import occupancy_commissioning as oc
from bms_tool.moi_identity import MoiIdentity
from bms_tool.mstp import header_crc
from bms_tool.native_occupancy_default import program_binding, saved_setting, verify_saved_change
from bms_tool.saved_device_assignment import assigned_application

from .test_controller_application import encoded, native_record
from .test_native_occupancy_default import files, saved
from .test_occupancy_commissioning import apply_request, wired_application
from .test_occupancy_commissioning import station as station

MODEL = "M4-CVM03050-0"


def example(acs, *, omit=None, saved_instance=2050):
    root_instance = 1 if acs == 67 else 1800
    name = "Example terminal"
    root_name = "Factory" if acs == 67 else name
    identity = {
        "device": "device,2050",
        "object-name": name,
        "model-name": MODEL,
        "firmware-revision": {66: "10.0.0.2125", 67: "11.0.2.8"}[acs],
        "vendor-identifier": 5,
    }
    values = {
        32527: CharacterString("8-1"),
        75: ObjectIdentifier((8, root_instance)),
        2390: CharacterString(root_name),
        70: CharacterString(MODEL),
        4128: Unsigned(acs),
        4129: Unsigned(65),
    }
    root = native_record(194, root_instance, [(k, encoded(v)) for k, v in values.items()])
    base = struct.pack("<6sHHIH", b"\x02\x00MOI\x00", 194, 1, 1, len(root) + 2) + root
    archive = files(base_files=(base, b"", b""))
    archive[3] = wired_application(archive[3], [50208])
    directory, data = bytearray(), bytearray()
    for prop, kind, value in (
        (75, 12, ((8 << 22) | saved_instance).to_bytes(4, "big")),
        (4128, 16, bytes([acs])),
        (4129, 16, bytes([65])),
        (70, 7, encoded(CharacterString(MODEL))),
        (2390, 7, encoded(CharacterString(name))),
    ):
        if prop == omit or (prop == 2390 and root_name == name):
            continue
        if kind == 7:
            flag, payload = 0x4F, b"\x1e" + value + b"\x1f" + bytes(5)
        else:
            flag, payload = 0x6F, len(data).to_bytes(2, "big")
            data.extend(value + bytes([header_crc(value) ^ 255]))
        body = struct.pack(">IHBBH", (8 << 22) | 1, prop, flag, kind, 194) + payload + bytes(2)
        directory.extend((len(body) + 2).to_bytes(2, "big") + body)
    return {3: archive[3], 11: bytes(directory), 12: bytes(data)}, identity


@pytest.mark.parametrize("acs", [66, 67])
def test_saved_identity_and_original_occupancy_wiring(acs):
    source, identity = example(acs)
    original = dict(source)
    effective = assigned_application(source, identity)
    selected = program_binding(effective)
    assert selected["device"] == identity["device"] and selected["name"] == identity["object-name"]
    assert oc.schedule_input(effective, selected) == oc.schedule_input(
        source[3], program_binding(source[3])
    )
    assert verify_saved_change(source, saved(source, 1), selected, 1)["other_saved_bytes_identical"]
    assert source == original and saved_setting(source, selected)["code"] == 0


@pytest.mark.parametrize("fault", [75, 70, 2390, 4128, 4129, "firmware", "different_id", "bad_crc"])
def test_saved_root_assignment_requires_independent_identity_evidence(fault):
    source, identity = example(
        67, omit=fault, saved_instance=2049 if fault == "different_id" else 2050
    )
    if fault == "firmware":
        identity["firmware-revision"] = "other"
    if fault == "bad_crc":
        source[12] = source[12][:4] + bytes([source[12][4] ^ 1]) + source[12][5:]
    with pytest.raises(ValueError):
        assigned_application(source, identity)


@pytest.mark.parametrize("acs", [66, 67])
async def test_review_apply_and_verify_on_a_captured_assigned_controller(station, acs):
    service, peer, previous = station
    source, identity = example(acs)
    original = service.storage.load(previous.capture_id)[0]
    record = service.storage.save(
        {
            "target": original["target"],
            "connector_config": original["connector_config"],
            "device": identity["device"],
            "identity": identity,
            "application": MoiIdentity(source[3]).summary(),
            "source_identity_matches": False,
        },
        source,
    )
    request = previous.model_copy(
        update={
            "device": identity["device"],
            "capture_id": record["id"],
            "snapshot_sha256": record["evidence_sha256"],
        }
    )
    peer.files = source
    assert [c["capture_id"] for c in service.occupancy_defaults.captures(request)["captures"]] == [
        record["id"]
    ]
    with pytest.raises(ValueError):
        service.check_capture(request)
    review = await service.occupancy_defaults.review(request)
    assert (
        review["binding"]["device"] == identity["device"]
        and review["binding"]["name"] == identity["object-name"]
    )
    receipt = await service.occupancy_defaults.apply(apply_request(request, review))
    assert receipt["result"]["status"] == "verified" and peer.writes == ["Unoccupied"]
    verify = oc.Verify(
        **record["target"],
        device=identity["device"],
        operation_id="saved-readback",
        receipt_id=review["receipt_id"],
    )
    final = await service.occupancy_defaults.verify(verify)
    assert final["latest_readback"]["status"] == "verified" and len(peer.writes) == 1
