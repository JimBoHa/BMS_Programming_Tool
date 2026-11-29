import struct
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from bacpypes3.primitivedata import CharacterString, ObjectIdentifier, Unsigned
from bms_tool import occupancy_commissioning as oc
from bms_tool.app import create_app
from bms_tool.application_files import ApplicationFiles
from bms_tool.native_occupancy_default import program_binding

from .test_controller_application import encoded, native_record
from .test_native_occupancy_default import files, saved


@pytest.mark.parametrize(
    "ports,valid", [([50208], True), ([50208, 3111], False), ([50208, 50208], False), ([], False)]
)
def test_schedule_source_and_driven_default_follow_the_native_graph(ports, valid):
    base = bytearray(files()[3])

    def wire(port):
        return b"\x3e" + b"".join(encoded(Unsigned(v)) for v in (0, 663, 1, port)) + b"\x3f"

    parent = native_record(
        575,
        12,
        [
            (75, encoded(ObjectIdentifier((575, 12)))),
            (32527, encoded(CharacterString("controller/logic"))),
            (3375, encoded(ObjectIdentifier((19, 37))) + encoded(ObjectIdentifier((524, 17)))),
            (3118, b"".join(wire(port) for port in ports)),
        ],
    )
    schedule = native_record(
        528,
        37,
        [
            (75, encoded(ObjectIdentifier((19, 37)))),
            (32527, encoded(CharacterString("controller/logic.19_37"))),
            (2390, encoded(CharacterString("Schedule input"))),
        ],
    )
    struct.pack_into("<I", base, 10, struct.unpack_from("<I", base, 10)[0] + 2)
    for record in (parent, schedule):
        base.extend(struct.pack("<H", len(record) + 2) + record)
    base = bytes(base)
    binding = program_binding(base)
    if valid:
        assert oc.schedule_input(base, binding) == {
            "object": "multi-state-value,37",
            "name": "Schedule input",
        }
    else:
        with pytest.raises(ValueError):
            oc.schedule_input(base, binding)


@pytest.mark.parametrize(
    "failure,budget,attempts,finished",
    [
        ("Application File operation rejected: no-response", 1, [0, 3, 3], True),
        ("Application File operation rejected: no-response", 0, [0, 3], False),
        ("Application File operation rejected: write-access-denied", 1, [0, 3], False),
        ("Unexpected station identity", 1, [0, 3], False),
    ],
)
async def test_ordinary_file_read_retries_only_a_missing_read_at_the_same_offset(
    monkeypatch, failure, budget, attempts, finished
):
    fs = ApplicationFiles(SimpleNamespace(), writable_files={3})
    seen = []

    async def exchange(session, request, expected):
        offset = int(request.accessMethod.streamAccess.fileStartPosition)
        seen.append(offset)
        if len(seen) == 2:
            raise ValueError(failure)
        data = b"abc" if offset == 0 else b"def"
        return SimpleNamespace(
            endOfFile=offset == 3,
            accessMethod=SimpleNamespace(
                streamAccess=SimpleNamespace(fileStartPosition=offset, fileData=data)
            ),
        )

    monkeypatch.setattr(fs, "exchange", exchange)
    session = {}
    if finished:
        assert await fs.read(session, 3, read_retries=budget) == b"abcdef"
        assert session["file_read_retries"] == [{"file": 3, "offset": 3}]
    else:
        with pytest.raises(ValueError, match="byte offset 3"):
            await fs.read(session, 3, read_retries=budget)
    assert seen == attempts


@pytest.mark.parametrize(
    "budget,misses,failed_at",
    [
        (12, {i: 1 for i in range(10)}, None),
        (6, {i: 1 for i in range(10)}, 6),
        (12, {2: 5}, 2),
    ],
)
async def test_large_file_read_bounds_missing_replies_per_file_and_offset(
    monkeypatch, budget, misses, failed_at
):
    fs = ApplicationFiles(SimpleNamespace(), writable_files={3})
    session = {}
    waiting = misses.copy()

    async def exchange(link, request, expected):
        offset = int(request.accessMethod.streamAccess.fileStartPosition)
        if waiting.get(offset, 0):
            waiting[offset] -= 1
            raise TimeoutError()
        return SimpleNamespace(
            endOfFile=offset == 9,
            accessMethod=SimpleNamespace(
                streamAccess=SimpleNamespace(fileStartPosition=offset, fileData=bytes([offset]))
            ),
        )

    async def short_delay(_):
        pass

    monkeypatch.setattr(fs, "exchange", exchange)
    monkeypatch.setattr("bms_tool.application_files.asyncio.sleep", short_delay)
    if failed_at is None:
        assert await fs.read(session, 3, read_retries=budget) == bytes(range(10))
    else:
        with pytest.raises(ValueError, match=f"byte offset {failed_at}:"):
            await fs.read(session, 3, read_retries=budget)
    attempted = [item["offset"] for item in session["file_read_retries"]]
    assert len(attempted) <= budget
    assert all(attempted.count(offset) <= 4 for offset in set(attempted))


@pytest.mark.parametrize(
    "name,ambiguous,valid",
    [
        ("OCC-SCHEDULE", False, True),
        ("Unrelated point", False, False),
        ("OCC-SCHEDULE", True, False),
    ],
)
def test_nested_occupancy_activity_preserves_its_binary_safety_input(name, ambiguous, valid):
    base = bytearray(files()[3])
    members = [(19, 37), (3, 50), (536, 9), (524, 17)]
    connections = [(0, 663, 2, 7000), (1, 663, 2, 7001), (2, 8000, 3, 50208)]
    if ambiguous:
        members.append((19, 38))
        connections.append((4, 663, 2, 7002))
    parent = native_record(
        575,
        12,
        [
            (75, encoded(ObjectIdentifier((575, 12)))),
            (32527, encoded(CharacterString("controller/logic"))),
            (3375, b"".join(encoded(ObjectIdentifier(oid)) for oid in members)),
            (
                3118,
                b"".join(
                    b"\x3e" + b"".join(encoded(Unsigned(value)) for value in wire) + b"\x3f"
                    for wire in connections
                ),
            ),
        ],
    )
    records = [parent]
    for kind, oid, title in [(528, members[0], name), (536, members[2], "Occupancy")]:
        records.append(
            native_record(
                kind,
                oid[1],
                [
                    (75, encoded(ObjectIdentifier(oid))),
                    (32527, encoded(CharacterString(f"controller/logic.{oid[0]}_{oid[1]}"))),
                    (2390, encoded(CharacterString(title))),
                ],
            )
        )
    struct.pack_into("<I", base, 10, struct.unpack_from("<I", base, 10)[0] + len(records))
    for record in records:
        base.extend(struct.pack("<H", len(record) + 2) + record)
    data = bytes(base)
    if valid:
        assert oc.schedule_input(data, program_binding(data)) == {
            "name": "OCC-SCHEDULE",
            "object": "multi-state-value,37",
        }
    else:
        with pytest.raises(ValueError, match="scheduled network input"):
            oc.schedule_input(data, program_binding(data))


@pytest.fixture
def station(tmp_path, monkeypatch):
    service = create_app(tmp_path).state.native_applications
    original = files()
    binding = program_binding(original[3])
    target = {"address": "40:5", "dnet": 40, "router": "192.0.2.1"}
    identity = {
        "device": binding["device"],
        "object-name": binding["name"],
        "model-name": binding["model"],
        "firmware-revision": "authored",
        "vendor-identifier": 5,
    }
    config = {"router": target["router"], "dnet": 40}
    app = object()
    peer = SimpleNamespace(
        files=original, state="Occupied", behavior="accept", commands=[None] * 16, writes=[]
    )
    monkeypatch.setattr(service.bacnet, "config", config)
    monkeypatch.setattr(service.bacnet, "require", lambda: app)
    monkeypatch.setattr(service.credentials, "get", lambda: {})
    monkeypatch.setattr(service, "available", lambda options: None)
    monkeypatch.setattr(service.instances, "_endpoint", lambda options, connection: None)
    capture = service.storage.save(
        {
            "target": target,
            "device": binding["device"],
            "identity": identity,
            "source_identity_matches": True,
            "connector_config": config,
        },
        original,
    )
    request = oc.Review(
        **target,
        device=binding["device"],
        operation_id="occupancy-example",
        capture_id=capture["id"],
        snapshot_sha256=capture["evidence_sha256"],
        desired="Unoccupied",
    )
    point = {"name": "Schedule input", "object": "multi-state-value,101"}

    @asynccontextmanager
    async def path(options):
        yield {"app": app, "config": config}

    async def read_files(*args):
        return peer.files

    async def states(*args, **kwargs):
        return {
            "default": peer.state,
            "effective": "Occupied",
            "schedule": "Occupied",
            "sensor": "Not Set",
            "override": "Not Set",
            "bypass": "Inactive",
            "bypass_timer": False,
        }

    async def settings(*args):
        return {
            **point,
            "labels": ["Unoccupied", "Occupied"],
            "fallback": 1,
            "priorities": list(peer.commands),
        }

    async def dispatch(
        path, session, binding, firmware, before, desired, *, before_send, read_exchange
    ):
        assert read_exchange == service.files.exchange
        assert await states() == before and binding["module"].startswith("524,")
        before_send(None)
        peer.writes.append(desired)
        if peer.behavior == "reject":
            return {"rejected": True, "acknowledged": False, "reason": "Write rejected"}
        if peer.behavior != "delayed":
            peer.state = desired
            peer.files = saved(original, 1)
        if peer.behavior == "drop-ack":
            raise TimeoutError("Reply lost")
        return {"rejected": False, "acknowledged": True}

    monkeypatch.setattr(service.path, "_path", path)
    monkeypatch.setattr(oc.PropertyEvidence, "pin", lambda *args: None)
    monkeypatch.setattr(oc, "schedule_input", lambda data, b: point)
    monkeypatch.setattr(oc, "ordinary_files", read_files)
    monkeypatch.setattr(oc.native, "observe", states)
    monkeypatch.setattr(oc, "settings", settings)
    monkeypatch.setattr(oc.native, "write_reviewed", dispatch)
    return service, peer, request


def apply_request(req, review, **updates):
    values = req.model_dump(exclude={"desired", "capture_id", "snapshot_sha256"})
    return oc.Apply(
        **{
            **values,
            "token": review["token"],
            "review_sha256": review["review_sha256"],
            "confirm": True,
            **updates,
        }
    )


@pytest.mark.parametrize(
    "behavior,expected,pending",
    [
        ("accept", "verified", False),
        ("reject", "rejected", False),
        ("drop-ack", "unknown", True),
        ("delayed", "original_observed", True),
    ],
)
async def test_field_outcomes_one_use_and_read_only_recovery(station, behavior, expected, pending):
    service, peer, request = station
    peer.behavior = behavior
    editor = service.occupancy_defaults
    assert editor.captures(request)["captures"][0]["capture_id"] == request.capture_id
    review = await editor.review(request)
    assert review["states"]["effective"] == "Occupied" and review["states"]["default"] == "Occupied"
    apply = apply_request(request, review)
    receipt = await editor.apply(apply)
    assert receipt["intent"]["id"] == review["receipt_id"]
    assert receipt["result"]["status"] == expected and receipt["pending"] is pending
    assert service.status()["receipts"][0]["change_kind"] == oc.KIND
    with pytest.raises(ValueError, match="Review"):
        await editor.apply(apply)
    if pending:
        assert editor.captures(request)["receipts"][0]["pending"]
        if behavior == "delayed":
            peer.state = "Unoccupied"
            peer.files = saved(peer.files, 1)
        result = await service.reconcile(
            operation_id="readback-example", receipt_id=review["receipt_id"]
        )
        assert not result["pending"] and result["latest_readback"]["status"] == "verified"
        assert result["latest_readback"]["states"]["effective"] == "Occupied"
    assert peer.writes == ["Unoccupied"]


@pytest.mark.parametrize(
    "cause", ["file", "schedule", "target", "digest", "operation", "retired", "firmware-review"]
)
async def test_stale_review_refused_before_dispatch(station, cause):
    service, peer, request = station
    editor = service.occupancy_defaults
    review = await editor.review(request)
    updates = {}
    if cause == "file":
        peer.files = {**peer.files, 12: peer.files[12] + b"x"}
    if cause == "schedule":
        peer.commands[3] = 2
    if cause == "target":
        updates["address"] = "40:6"
    if cause == "digest":
        updates["review_sha256"] = "0" * 64
    if cause == "operation":
        updates["operation_id"] = "different-operation"
    if cause == "retired":
        service.cancel(request.operation_id)
    if cause == "firmware-review":
        service.plans[review["token"]]["body"]["identity"]["firmware-revision"] = "changed"
    with pytest.raises(ValueError):
        await editor.apply(apply_request(request, review, **updates))
    assert not peer.writes and not service.storage.receipts()


async def test_already_configured_is_read_only(station):
    service, peer, request = station
    review = await service.occupancy_defaults.review(
        request.model_copy(update={"desired": "Occupied"})
    )
    assert review["status"] == "already_configured" and "token" not in review
    assert not peer.writes
