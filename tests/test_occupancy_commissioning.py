import struct
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from bacpypes3.apdu import ReadPropertyMultipleACK
from bacpypes3.basetypes import (
    DateTime,
    ErrorType,
    PriorityValue,
    ReadAccessResult,
    ReadAccessResultElement,
    ReadAccessResultElementChoice,
)
from bacpypes3.object import FileObject, MultiStateValueObject
from bacpypes3.primitivedata import (
    CharacterString,
    Null,
    ObjectIdentifier,
    PropertyIdentifier,
    Unsigned,
)
from bms_tool import occupancy_commissioning as oc
from bms_tool import occupancy_elapsed_time as timer
from bms_tool.app import create_app
from bms_tool.application_files import ApplicationFiles
from bms_tool.native_occupancy_default import program_binding

from .test_controller_application import encoded, native_record
from .test_native_occupancy_default import files, saved
from .test_occupancy_elapsed_time import counter_files, with_time


def wired_application(application, ports):
    base = bytearray(application)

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
    return bytes(base)


@pytest.mark.parametrize(
    "ports,valid", [([50208], True), ([50208, 3111], False), ([50208, 50208], False), ([], False)]
)
def test_schedule_source_and_driven_default_follow_the_native_graph(ports, valid):
    base = wired_application(files()[3], ports)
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
    "apdu,fault",
    [
        (480, None),
        (128, None),
        (480, "unsupported"),
        (480, "denied"),
        (480, "wrong object"),
        (480, "changed directory"),
        (480, "changed saved bytes"),
    ],
)
async def test_read_ordinary_files_validates_both_directories_and_saved_bytes(apdu, fault):
    payload = {3: b"base", 11: b"index", 12: b"saved data"}
    metadata = {
        obj: {
            "object-identifier": ObjectIdentifier(("file", obj)),
            "file-type": CharacterString(".moi" if obj == 3 else ".bin"),
            "file-size": Unsigned(len(data)),
            "modification-date": DateTime("2026-01-05 12:00:00"),
        }
        for obj, data in payload.items()
    }
    batches, singles, files_read = [], [], []

    async def single(session, obj, prop):
        if obj == "device,42":
            return {"max-apdu-length-accepted": apdu, "system-status": 0}[prop]
        singles.append((obj, prop))
        return metadata[int(ObjectIdentifier(obj)[1])][prop]

    async def exchange(session, request, expected):
        assert expected is ReadPropertyMultipleACK
        specs = request.listOfReadAccessSpecs
        batches.append([str(spec.objectIdentifier) for spec in specs])
        if fault == "unsupported":
            raise ValueError("Application File operation rejected: unrecognized-service")
        rows = []
        for spec in specs:
            i = int(spec.objectIdentifier[1])
            results = []
            for ref in spec.listOfPropertyReferences:
                prop = ref.propertyIdentifier
                assert ref.propertyArrayIndex is None
                value = metadata[i][str(prop)]
                assert isinstance(value, FileObject.get_property_type(PropertyIdentifier(prop)))
                if (
                    fault == "changed directory"
                    and len(batches) == 2
                    and i == 11
                    and str(prop) == "file-size"
                ):
                    value = Unsigned(int(value) + 1)
                choice = ReadAccessResultElementChoice(propertyValue=value)
                if fault == "denied" and i == 12:
                    choice = ReadAccessResultElementChoice(
                        propertyAccessError=ErrorType(
                            errorClass="property", errorCode="read-access-denied"
                        )
                    )
                results.append(ReadAccessResultElement(propertyIdentifier=prop, readResult=choice))
            obj = (
                ObjectIdentifier(("file", 13))
                if fault == "wrong object" and i == 12
                else spec.objectIdentifier
            )
            rows.append(ReadAccessResult(objectIdentifier=obj, listOfResults=results))
        return ReadPropertyMultipleACK(listOfReadAccessResults=rows)

    async def contents(session, i, *, chunk, read_retries, slow_read):
        assert slow_read
        assert 32 <= chunk <= 416 and 1 <= read_retries <= 12
        files_read.append(i)
        if fault == "changed saved bytes" and files_read.count(12) == 2:
            return b"different!"
        return payload[i]

    service = SimpleNamespace(
        path=SimpleNamespace(_read=single),
        files=SimpleNamespace(ordinary_read_exchange=exchange, read=contents),
    )
    call = oc.ordinary_files(service, {}, "device,42")
    if fault in ("denied", "wrong object"):
        with pytest.raises(ValueError, match="grouped"):
            await call
        assert not singles and not files_read
    elif fault in ("changed directory", "changed saved bytes"):
        with pytest.raises(ValueError, match="changed"):
            await call
    else:
        assert await call == payload
        assert files_read == [3, 11, 12, 11, 12]
        assert len(singles) == (24 if apdu == 128 or fault == "unsupported" else 0)
        assert batches == ([["file,3", "file,11", "file,12"]] * 2 if apdu == 480 else [])


@pytest.mark.parametrize(
    "fault", [None, "unsupported service", "denied", "wrong point", "invalid slot"]
)
async def test_schedule_review_reads_all_priority_slots_and_checks_quality(monkeypatch, fault):
    point = {"object": "multi-state-value,37", "name": "Schedule input"}
    slots = [PriorityValue(null=Null(())) for i in range(16)]
    slots[5] = PriorityValue(unsigned=Unsigned(9 if fault == "invalid slot" else 2))
    data = {
        75: point["object"],
        77: point["name"],
        81: False,
        103: 0,
        110: ["Not Set", "Occupied", "Unoccupied"],
        104: 1,
        87: slots,
    }
    single_calls = []

    def typed(prop):
        return MultiStateValueObject.get_property_type(PropertyIdentifier(prop))(data[prop])

    async def exchange(session, request, expected):
        assert expected is ReadPropertyMultipleACK
        (spec,) = request.listOfReadAccessSpecs
        assert str(spec.objectIdentifier) == point["object"]
        if fault == "unsupported service":
            raise ValueError("Application File operation rejected: unrecognized-service")
        results = []
        for ref in spec.listOfPropertyReferences:
            prop = int(ref.propertyIdentifier)
            value = ReadAccessResultElementChoice(propertyValue=typed(prop))
            if fault == "denied" and prop == 87:
                value = ReadAccessResultElementChoice(
                    propertyAccessError=ErrorType(
                        errorClass="property", errorCode="read-access-denied"
                    )
                )
            results.append(ReadAccessResultElement(propertyIdentifier=prop, readResult=value))
        return ReadPropertyMultipleACK(
            listOfReadAccessResults=[
                ReadAccessResult(
                    objectIdentifier="multi-state-value,2"
                    if fault == "wrong point"
                    else point["object"],
                    listOfResults=results,
                )
            ]
        )

    async def read(session, budget, obj, number, schema, **timing):
        assert obj == point["object"] and schema is MultiStateValueObject
        single_calls.append(number)
        if number == 77 and single_calls.count(77) == 1:
            return None, {"status": "timeout"}
        return typed(number), {"status": "ok"}

    service = SimpleNamespace(
        path=SimpleNamespace(timeout=1, request_gap=0),
        files=SimpleNamespace(ordinary_read_exchange=exchange),
    )
    monkeypatch.setattr(
        oc, "ApplicationWire", lambda _: SimpleNamespace(reader=SimpleNamespace(read=read))
    )
    result = oc.settings(service, {}, point)
    if fault in ("denied", "wrong point", "invalid slot"):
        with pytest.raises(ValueError):
            await result
        assert not single_calls
    else:
        assert await result == {
            **point,
            "labels": data[110],
            "fallback": 1,
            "priorities": [None] * 5 + [2] + [None] * 10,
        }
        assert single_calls == ([75, 77, 77, 81, 103, 110, 104, 87] if fault else [])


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
def station(tmp_path, monkeypatch, request):
    service = create_app(tmp_path).state.native_applications
    original = getattr(request, "param", files)()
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
        assert read_exchange == service.files.ordinary_read_exchange
        assert await states() == before and binding["module"].startswith("524,")
        before_send(None)
        peer.writes.append(desired)
        if peer.behavior == "reject":
            return {"rejected": True, "acknowledged": False, "reason": "Write rejected"}
        if peer.behavior != "delayed":
            peer.state = desired
            peer.files = saved(peer.files, 1)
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


@pytest.mark.parametrize("station", [counter_files], indirect=True)
@pytest.mark.parametrize(
    "fault",
    [
        "none",
        "lost-ack",
        "other",
        "inactive-proof",
        "reset",
        "implausible",
        "bad-crc",
        "lost-proof",
        "unchanged-without-counter",
    ],
)
async def test_counter_evidence_in_ordinary_apply_and_read_only_reconciliation(
    station, monkeypatch, fault
):
    service, peer, request = station
    plain = oc.ordinary_files
    position = timer.selected_counter(peer.files)["offset"]
    samples = []

    async def read_clock(session, groups, exchange):
        oid, _, fields = groups[0]
        assert fields == (75, 77, 81, 103, 111, 33)
        seconds = 100 + len(samples)
        if fault in ("inactive-proof", "unchanged-without-counter") and not samples:
            seconds = 50
        if fault == "lost-proof" and samples:
            raise TimeoutError("No readback")
        if fault == "implausible" and samples:
            seconds = 9000
        samples.append(seconds)
        return {
            (oid, field): value
            for field, value in zip(
                fields,
                [oid, "Equipment status", False, 0, (0, 0, 0, 0), Unsigned(seconds)],
                strict=True,
            )
        }

    async def read_files(*args):
        data = await plain(*args)
        if peer.writes and peer.state == "Unoccupied" and fault != "unchanged-without-counter":
            data = with_time(data, position, 70 if fault == "reset" else 100)
            if fault == "bad-crc":
                data[12] = (
                    data[12][: position + 4]
                    + bytes([data[12][position + 4] ^ 1])
                    + data[12][position + 5 :]
                )
            if fault == "other":
                data[12] = bytes([data[12][0] ^ 1]) + data[12][1:]
        return data

    monkeypatch.setattr(timer.native, "read_property_group", read_clock)
    monkeypatch.setattr(oc, "ordinary_files", read_files)
    editor = service.occupancy_defaults
    review = await editor.review(request)
    assert review["elapsed_active_time_review"]["status"] == (
        "unavailable" if fault in ("inactive-proof", "unchanged-without-counter") else "observed"
    )
    if fault == "lost-ack":
        peer.behavior = "drop-ack"
    outcome = await editor.apply(apply_request(request, review))
    result = outcome["result"]
    if fault == "lost-ack":
        assert result["status"] == "unknown"
        outcome = await service.reconcile(
            operation_id="counter-readback", receipt_id=review["receipt_id"]
        )
        result = outcome["latest_readback"]
    if fault in ("none", "lost-ack"):
        assert result["status"] == "verified"
        proof = result["preservation"]
        assert proof["other_configuration_preserved"] and not proof["other_saved_bytes_identical"]
        assert proof["elapsed_active_time"]["saved_seconds"] == 100
        assert [v["seconds"] for v in proof["elapsed_active_time"]["after"]] == [101, 102]
    elif fault == "unchanged-without-counter":
        assert (
            result["status"] == "verified" and result["preservation"]["other_saved_bytes_identical"]
        )
    else:
        assert result["status"] == "unknown" and outcome["pending"]
    assert peer.writes == ["Unoccupied"]
