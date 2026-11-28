"""Review one standard multistate relinquish default without taking a command slot."""

import asyncio
import hashlib
import json
import secrets
import sqlite3
import time
from contextlib import closing

from bacpypes3.apdu import ErrorRejectAbortNack, SimpleAckPDU, WritePropertyRequest
from bacpypes3.object import DeviceObject, MultiStateValueObject
from bacpypes3.primitivedata import ObjectIdentifier, Unsigned
from fastapi import APIRouter
from pydantic import Field, field_validator

from .application_wire import ApplicationWire
from .bacnet_exchange import confirmed_exchange
from .bacnet_values import json_value
from .device_details import DeviceDetailsRequest
from .property_evidence import PropertyEvidence, ReadBudget
from .storage import Conflict


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


class FallbackTarget(DeviceDetailsRequest):
    object_id: str = Field(max_length=80)

    @field_validator("object_id")
    @classmethod
    def multistate(cls, value):
        try:
            oid = ObjectIdentifier(value)
        except (ValueError, TypeError) as exc:
            raise ValueError("Select one concrete Multi-state Value object.") from exc
        if int(oid[0]) != 19 or int(oid[1]) >= 4194303:
            raise ValueError("Select one concrete Multi-state Value object.")
        return str(oid)


class FallbackReview(FallbackTarget):
    expected_snapshot: str = Field(pattern=r"^[0-9a-f]{64}$")
    state: int = Field(strict=True, ge=1, le=256)


class FallbackReceipt(FallbackTarget):
    receipt_id: str = Field(pattern=r"^[0-9a-f]{32}$")


def target_of(options):
    return options.model_dump(include=set(FallbackTarget.model_fields))


class PointFallbacks:
    def __init__(self, path, store):
        self.path = path
        self.store = store
        self.wire = ApplicationWire(path)
        self.generation = secrets.token_hex(16)
        with closing(store.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS point_fallback_changes ("
                "id TEXT PRIMARY KEY, station TEXT NOT NULL, status TEXT NOT NULL, body TEXT NOT NULL)"
            )
            db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS point_fallback_pending "
                "ON point_fallback_changes(station) WHERE status IN ('dispatching','uncertain')"
            )

    async def snapshot(self, session, options):
        PropertyEvidence.pin(session, options.router)
        dev = options.device
        obj = options.object_id
        budget = ReadBudget(max_requests=32)

        async def prop(oid, key):
            evidence = self.wire.reader
            value, receipt = await evidence.read(
                session,
                budget,
                oid,
                key,
                DeviceObject if oid == dev else MultiStateValueObject,
                timeout=self.path.timeout,
                request_gap=self.path.request_gap,
            )
            if receipt["status"] != "ok":
                raise ValueError(f"Cannot verify {key} on {oid}: {receipt['status']}.")
            return value

        async def identity():
            if (
                str(await prop(dev, "object-identifier")) != dev
                or str(await prop(obj, "object-identifier")) != obj
            ):
                raise ValueError("Controller or point identity differs from the selection.")
            return {
                "device": dev,
                "name": str(await prop(dev, "object-name")),
                "vendor": int(await prop(dev, "vendor-identifier")),
                "model": str(await prop(dev, "model-name")),
                "firmware": str(await prop(dev, "firmware-revision")),
                "point_name": str(await prop(obj, "object-name")),
            }

        first = await identity()
        count = int(await prop(obj, "number-of-states"))
        if not 2 <= count <= 256:
            raise ValueError("This editor requires 2 to 256 named states.")
        labels = [str(v) for v in await prop(obj, "state-text")]
        if (
            len(labels) != count
            or len(set(s.strip().casefold() for s in labels)) != count
            or any(not s.strip() or len(s) > 256 for s in labels)
        ):
            raise ValueError("The controller did not provide a unique label for every state.")
        default = int(await prop(obj, "relinquish-default"))
        slots = json_value(await prop(obj, "priority-array"))
        if not isinstance(slots, list) or len(slots) != 16 or not 1 <= default <= count:
            raise ValueError("The controller did not return a valid default and 16 priority slots.")
        commands = []
        for slot in slots:
            if isinstance(slot, dict) and slot.get("type") == "null" and slot.get("value") is None:
                commands.append(None)
            elif (
                isinstance(slot, dict)
                and slot.get("type") == "unsigned"
                and type(slot.get("value")) is int
                and 1 <= slot["value"] <= count
            ):
                commands.append(slot["value"])
            else:
                raise ValueError("A command slot has an unexpected type or state.")
        value = int(await prop(obj, "present-value"))
        if (
            value != next((v for v in commands if v is not None), default)
            or bool(await prop(obj, "out-of-service"))
            or int(await prop(obj, "reliability")) != 0
            or list(await prop(obj, "status-flags"))[1]
        ):
            raise ValueError("The input quality or winning command could not be confirmed.")
        if await identity() != first:
            raise ValueError("The controller or named point changed during inspection.")
        interface = {
            k: session["config"].get(k) for k in ("local_address", "instance", "router", "dnet")
        }
        return {
            "target": target_of(options),
            "interface": interface,
            "identity": first,
            "states": labels,
            "default": default,
            "commands": commands,
            "value": value,
        }

    async def inspect(self, options: FallbackTarget):
        async with asyncio.timeout(60), self.path._path(options) as session:
            data = await self.snapshot(session, options)
        return {"reading": data, "snapshot": fingerprint(data)}

    async def review(self, options: FallbackReview):
        result = await self.inspect(options)
        prior = result["reading"]
        if result["snapshot"] != options.expected_snapshot:
            raise ValueError("The field reading changed. Read the input again.")
        if options.state > len(prior["states"]) or options.state == prior["default"]:
            raise ValueError("Choose a different state from this input's state list.")
        key = fingerprint(target_of(options))
        data = {
            "id": secrets.token_hex(16),
            "status": "reviewed",
            "before": prior,
            "requested": options.state,
            "expires": time.time() + 180,
        }
        with closing(self.store.connect()) as db, db:
            if db.execute(
                "SELECT 1 FROM point_fallback_changes WHERE station=? AND status IN ('dispatching','uncertain')",
                (key,),
            ).fetchone():
                raise ValueError("An earlier change needs readback before reviewing another edit.")
            db.execute(
                "INSERT INTO point_fallback_changes VALUES (?,?,?,?)",
                (data["id"], key, "reviewed", encoded({**data, "generation": self.generation})),
            )
        return data

    def _get(self, options):
        with closing(self.store.connect()) as db:
            row = db.execute(
                "SELECT body FROM point_fallback_changes WHERE id=? AND station=?",
                (options.receipt_id, fingerprint(target_of(options))),
            ).fetchone()
        if row is None:
            raise ValueError("No fallback receipt matches this controller, route and point.")
        return json.loads(row["body"])

    def history(self, options: FallbackTarget):
        with closing(self.store.connect()) as db:
            rows = db.execute(
                "SELECT body FROM point_fallback_changes WHERE station=? "
                "AND status <> 'reviewed' ORDER BY rowid DESC LIMIT 30",
                (fingerprint(target_of(options)),),
            ).fetchall()
        return [self._public(json.loads(r["body"])) for r in rows]

    @staticmethod
    def _public(data):
        receipt = {k: v for k, v in data.items() if k != "generation"}
        if receipt.get("error"):
            receipt["error_is_historical"] = bool(receipt.get("after")) and receipt["status"] in {
                "verified",
                "requested-value-observed",
                "requested-value-observed-priorities-changed",
                "original-value-observed",
            }
        return receipt

    def _transition(self, data, prior, status, **updates):
        changed = {**data, **updates, "status": status}
        with closing(self.store.connect()) as db, db:
            try:
                cur = db.execute(
                    "UPDATE point_fallback_changes SET status=?,body=? WHERE id=? AND status=?",
                    (status, encoded(changed), data["id"], prior),
                )
            except sqlite3.IntegrityError as exc:
                if exc.sqlite_errorcode != sqlite3.SQLITE_CONSTRAINT_UNIQUE:
                    raise
                raise Conflict("Another fallback change on this point needs readback.") from exc
            if cur.rowcount != 1:
                raise ValueError("The review was already consumed. Read the saved change.")
        return changed

    async def apply(self, options: FallbackReceipt):
        async with asyncio.timeout(90), self.path._path(options) as session:
            data = self._get(options)
            if data["status"] != "reviewed":
                raise ValueError("This review was already consumed.")
            if data["generation"] != self.generation or time.time() >= data["expires"]:
                self._transition(data, "reviewed", "expired")
                raise ValueError("This review expired. Read and review the point again.")
            if await self.snapshot(session, options) != data["before"]:
                self._transition(data, "reviewed", "stale")
                raise ValueError(
                    "The controller, state labels or command slots changed after review."
                )
            if time.time() >= data["expires"]:
                self._transition(data, "reviewed", "expired")
                raise ValueError("The review expired during the field check.")
            req = WritePropertyRequest(
                objectIdentifier=ObjectIdentifier(options.object_id),
                propertyIdentifier="relinquish-default",
                propertyValue=Unsigned(data["requested"]),
                destination=session["target"],
            )
            data = self._transition(data, "reviewed", "dispatching", dispatch_at=time.time())
            try:
                async with self.wire.receive(session, req) as proof:
                    try:
                        reply = await confirmed_exchange(
                            session["app"], req, single_attempt=True, response_timeout=4
                        )
                    except ErrorRejectAbortNack as failure:
                        reply = failure
                self.wire.validate(reply, session, req, proof)
                if isinstance(reply, ErrorRejectAbortNack):
                    return self._public(
                        self._transition(data, "dispatching", "rejected", error=str(reply))
                    )
                if not isinstance(reply, SimpleAckPDU) or reply.apduService != req.apduService:
                    raise ValueError("Unexpected WriteProperty acknowledgement.")
                data = self._transition(data, "dispatching", "uncertain", acknowledged=True)
            except asyncio.CancelledError:
                self._transition(
                    data, "dispatching", "uncertain", error="Cancelled after dispatch."
                )
                raise
            except Exception as exc:
                return self._public(
                    self._transition(data, "dispatching", "uncertain", error=str(exc))
                )
            return await self._verify(session, options, data)

    async def _verify(self, session, options, data):
        try:
            current = await self.snapshot(session, options)
        except Exception as exc:
            return self._public(self._transition(data, data["status"], "uncertain", error=str(exc)))
        prior = data["before"]
        same = all(current[k] == prior[k] for k in ("identity", "states", "interface", "target"))
        commands_preserved = current["commands"] == prior["commands"]
        status = "uncertain"
        if same and current["default"] == data["requested"]:
            if commands_preserved:
                status = "verified" if data.get("acknowledged") else "requested-value-observed"
            else:
                status = "requested-value-observed-priorities-changed"
        elif same and current["default"] == prior["default"] and not data.get("acknowledged"):
            status = "original-value-observed"
        update = self._transition(
            data,
            data["status"],
            status,
            after=current,
            verified_at=time.time(),
            command_slots_preserved=commands_preserved,
        )
        return self._public(update)

    async def verify(self, options: FallbackReceipt):
        async with asyncio.timeout(60), self.path._path(options) as session:
            data = self._get(options)
            if data["status"] not in ("dispatching", "uncertain"):
                return self._public(data)
            if data["status"] == "dispatching" and time.time() < data["dispatch_at"] + 90:
                raise ValueError(
                    "The field transaction is still active. Check its receipt again shortly."
                )
            return await self._verify(session, options, data)


def fallback_router(path, store):
    service = PointFallbacks(path, store)
    router = APIRouter(prefix="/api/bacnet/point-default")
    router.add_api_route("/read", service.inspect, methods=["POST"])
    router.add_api_route("/review", service.review, methods=["POST"])
    router.add_api_route("/apply", service.apply, methods=["POST"])
    router.add_api_route("/verify", service.verify, methods=["POST"])
    router.add_api_route("/history", service.history, methods=["POST"])
    return router
