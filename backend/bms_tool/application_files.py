"""Owned BACnet backup/restore and stream File transfers.

No vendor executable is launched. The adapter supplies its negotiated File IDs
and credentials; this layer handles routing, bounded chunks and single dispatch.
Firmware and boot Files are outside the application-transfer File allowlist.
"""

import asyncio
import hashlib
import time

from bacpypes3.apdu import (
    AbortPDU,
    AbortReason,
    AtomicReadFileACK,
    AtomicReadFileRequest,
    AtomicWriteFileACK,
    AtomicWriteFileRequest,
    ErrorRejectAbortNack,
    ReadPropertyACK,
    ReadPropertyMultipleACK,
    ReadPropertyMultipleRequest,
    ReadPropertyRequest,
    ReinitializeDeviceRequest,
    SimpleAckPDU,
)
from bacpypes3.basetypes import (
    AtomicReadFileRequestAccessMethodChoice,
    AtomicReadFileRequestAccessMethodChoiceStreamAccess,
    AtomicWriteFileRequestAccessMethodChoice,
    AtomicWriteFileRequestAccessMethodChoiceStreamAccess,
)

from . import native_preflight_reads as preflight
from .application_wire import ApplicationWire
from .bacnet_exchange import (
    confirmed_exchange,
    validate_block_reply_timeout,
    validate_restore_reply_timeout,
)

MAX_FILE_BYTES = 2 * 1024 * 1024
STATES = frozenset({"start-backup", "end-backup", "start-restore", "end-restore"})
ROUTED_BLOCK_PAUSE = 0.25
REPAIR_BLOCK_PAUSE = 1.25
SLOW_ROUTED_BLOCK_PAUSE = 1.25


class MissingFileReply(ValueError):
    """Local read timeout without an observed matching response or rejected candidate."""


class MissingBlockReply(TimeoutError):
    """One dispatched, observed application block received no reply."""


class MissingPollReply(TimeoutError):
    """An owned read-only poll reached the wire but no reply was observed."""


class MissingElapsedReply(TimeoutError):
    """A dispatched elapsed-counter property read received no candidate response."""


class ReadDispatch:
    """Evidence that an owned request reached the wire and was awaiting its reply."""

    invoke_id = None
    downstream_returned = False
    waiting = False

    def packet(self, event, data, **fields):
        if event == "native_apdu_handoff":
            self.invoke_id = fields["invoke_id"]

    def note(self, event, **fields):
        if event == "downstream_call_return":
            self.downstream_returned = True
        elif event == "awaiting_owned_future":
            self.waiting = True


def _unanswered(request, proof, error, dispatch):
    if (
        not proof
        or proof.get("response") is not None
        or proof.get("ignored_candidates") != 0
        or request.apduInvokeID is None
        or dispatch is None
        or dispatch.invoke_id != request.apduInvokeID
        or not dispatch.downstream_returned
        or not dispatch.waiting
    ):
        return False
    return isinstance(error, TimeoutError) or (
        isinstance(error, AbortPDU)
        and error.apduSrv is False
        and error.apduAbortRejectReason == AbortReason.noResponse
        and error.apduInvokeID == request.apduInvokeID
    )


def local_read_silence(request, proof, error, dispatch):
    return isinstance(request, AtomicReadFileRequest) and _unanswered(
        request, proof, error, dispatch
    )


def stream_request(file_id, offset, chunk):
    return AtomicReadFileRequest(
        fileIdentifier=(10, file_id),
        accessMethod=AtomicReadFileRequestAccessMethodChoice(
            streamAccess=AtomicReadFileRequestAccessMethodChoiceStreamAccess(
                fileStartPosition=offset,
                requestedOctetCount=chunk,
            )
        ),
    )


def _guard_dispatch(deadline, before_send):
    """Exclude only synchronous, local pre-dispatch work from the I/O watchdog."""
    if before_send is None:
        return None

    def prepare(packet):
        loop = asyncio.get_running_loop()
        start = loop.time()
        limit = deadline.when()
        if deadline.expired() or limit is None or start >= limit:
            raise TimeoutError("The file exchange expired before dispatch.")
        before_send(packet)
        # confirmed_exchange starts its response clock after this callback.
        # Preserve time already spent on asynchronous setup, and leave the
        # enclosing operation deadline, cancellation and APDU timeout alone.
        deadline.reschedule(limit + (loop.time() - start))

    return prepare


class ApplicationFiles:
    def __init__(
        self,
        path,
        *,
        writable_files,
        timeout=4,
        gap=0.02,
        block_reply_timeout=None,
        restore_reply_timeout=None,
    ):
        self.path = path
        self.writable_files = frozenset(writable_files)
        if not self.writable_files or not self.writable_files <= {3, 11, 12}:
            raise ValueError("Application profile cannot admit firmware or boot File objects.")
        self.timeout, self.gap = timeout, gap
        self.block_reply_timeout = block_reply_timeout
        self.restore_reply_timeout = restore_reply_timeout
        self.wire = ApplicationWire(path)

    @property
    def block_reply_timeout(self):
        return self._block_reply_timeout

    @block_reply_timeout.setter
    def block_reply_timeout(self, value):
        if value is not None:
            validate_block_reply_timeout(value)
        self._block_reply_timeout = value

    @property
    def restore_reply_timeout(self):
        return self._restore_reply_timeout

    @restore_reply_timeout.setter
    def restore_reply_timeout(self, value):
        if value is not None:
            validate_restore_reply_timeout(value)
        self._restore_reply_timeout = value

    async def exchange(
        self, session, request, expected, *, before_send=None, track_read=False, track_block=False
    ):
        self.path._guard(session)
        delay = self.gap - (time.monotonic() - session.get("last_file_request", 0))
        if delay > 0:
            await asyncio.sleep(delay)
        request.pduDestination = session["target"]
        session["last_file_request"] = time.monotonic()
        proof = None
        poll = (
            session.get("track_observation_poll") is True
            and isinstance(request, ReadPropertyMultipleRequest)
            and expected is ReadPropertyMultipleACK
            and before_send is None
        )
        track_file = track_read and isinstance(request, AtomicReadFileRequest)
        station_read = (
            preflight.KEY in session
            and isinstance(request, ReadPropertyRequest)
            and expected is ReadPropertyACK
            and before_send is None
            and request.propertyArrayIndex is None
            and preflight.atomic_property(session, int(request.propertyIdentifier))
        )
        elapsed = (
            isinstance(request, ReadPropertyRequest)
            and expected is ReadPropertyACK
            and before_send is None
            and request.propertyArrayIndex is None
            # Identity, health, priority array and elapsed history of the
            # single binary point selected by counter_reads.
            and int(request.propertyIdentifier)
            in (15, 16, 33, 36, 75, 77, 81, 85, 87, 103, 111, 112, 114, 115)
            and session.get("elapsed_probe_property")
            == (str(request.objectIdentifier), int(request.propertyIdentifier))
        )
        delayed_block = (
            self.block_reply_timeout is not None
            and isinstance(request, AtomicWriteFileRequest)
            and expected is AtomicWriteFileACK
            and str(request.fileIdentifier) == "file,3"
            and before_send is not None
        )
        if track_block and not delayed_block:
            raise ValueError("Tracking a block requires a timed application write.")
        dispatch = (
            ReadDispatch() if poll or track_file or station_read or elapsed or track_block else None
        )
        timeout = self.block_reply_timeout if delayed_block else self.timeout
        timing = (
            {"block_reply_timeout": timeout} if delayed_block else {"response_timeout": timeout}
        )
        if (
            self.restore_reply_timeout is not None
            and self.writable_files == {3}
            and isinstance(request, ReinitializeDeviceRequest)
            and str(request.reinitializedStateOfDevice) in ("start-restore", "end-restore")
            and expected is SimpleAckPDU
            and callable(before_send)
        ):
            timeout = self.restore_reply_timeout
            timing = {"restore_reply_timeout": timeout}
        try:
            async with self.wire.receive(session, request) as proof:
                async with asyncio.timeout(timeout + 2) as deadline:
                    reply = await confirmed_exchange(
                        session["app"],
                        request,
                        single_attempt=True,
                        before_send=_guard_dispatch(deadline, before_send),
                        **timing,
                        **({"observer": dispatch} if dispatch else {}),
                    )
            session["last_application_wire"] = self.wire.validate(reply, session, request, proof)
        except (ErrorRejectAbortNack, TimeoutError) as exc:
            if track_block and _unanswered(request, proof, exc, dispatch):
                raise MissingBlockReply("No response to this application block.") from exc
            if elapsed and _unanswered(request, proof, exc, dispatch):
                raise MissingElapsedReply("No reply to an elapsed-counter property read.") from exc
            if station_read and _unanswered(request, proof, exc, dispatch):
                raise preflight.NoPropertyReply("Unanswered station property read.") from exc
            if poll and _unanswered(request, proof, exc, dispatch):
                raise MissingPollReply("No reply to this observation poll.") from exc
            if local_read_silence(request, proof, exc, dispatch):
                raise MissingFileReply("No reply to the application File read.") from exc
            if isinstance(exc, TimeoutError):
                raise
            raise ValueError("Application File operation rejected: " + str(exc)) from exc
        self.path._guard(session)
        if isinstance(reply, ErrorRejectAbortNack):
            raise ValueError("Application File operation rejected: " + str(reply))
        if (
            not isinstance(reply, expected)
            or reply.pduSource != session["target"]
            or reply.apduInvokeID != request.apduInvokeID
            or reply.apduService != request.apduService
        ):
            raise ValueError(
                "Application reply does not match its station, service or transaction."
            )
        return reply

    async def state(self, session, state, *, password=None, before_send=None):
        if state not in STATES:
            raise ValueError("Only backup/restore lifecycle states are supported.")
        request = ReinitializeDeviceRequest(
            reinitializedStateOfDevice=state,
            **({"password": password} if password is not None else {}),
        )
        await self.exchange(session, request, SimpleAckPDU, before_send=before_send)

    async def read(
        self, session, file_id, *, chunk=416, recovery=None, recovery_limit=1, check_progress=None
    ):
        if check_progress is not None and (file_id != 3 or recovery is not None):
            raise ValueError("Progress checks require an uninterrupted staged File 3 read.")
        if type(recovery_limit) is not int or not 1 <= recovery_limit <= 3:
            raise ValueError("Allow one to three additional backup reads.")
        if recovery_limit > 1 and recovery is None:
            raise ValueError("Additional reads require an active verification record.")
        if type(file_id) is not int or not 1 <= file_id <= 4194302:
            raise ValueError("Select an actual File identifier.")
        if type(chunk) is not int or not 32 <= chunk <= 416:
            raise ValueError("Application File chunk exceeds the unsegmented profile.")
        result = bytearray()
        for _ in range(8192):
            offset = len(result)
            request = stream_request(file_id, offset, chunk)
            extra = None
            recoverable = (
                recovery is not None
                and file_id in (3, 11, 12)
                and len(recovery) < recovery_limit
                and all(
                    event.get("verified") is True
                    and (event["file"], event["offset"]) != (file_id, offset)
                    for event in recovery
                )
            )
            try:
                try:
                    reply = await self.exchange(
                        session,
                        request,
                        AtomicReadFileACK,
                        **({"track_read": True} if recoverable else {}),
                    )
                except MissingFileReply:
                    # One extra read per missing block. All files share the
                    # same budget. The extra exchange is never retried.
                    if not recoverable:
                        raise
                    self.path._guard(session)
                    extra = {
                        "file": file_id,
                        "offset": offset,
                        "requested": chunk,
                        "original_invoke_id": request.apduInvokeID,
                        "reason": "local-no-response",
                        "verified": False,
                    }
                    recovery.append(extra)

                    def distinct(packet, event=extra):
                        if packet.apduInvokeID == event["original_invoke_id"]:
                            raise ValueError("Backup recovery must use a new transaction.")
                        event["additional_invoke_id"] = packet.apduInvokeID

                    reply = await self.exchange(
                        session,
                        stream_request(file_id, offset, chunk),
                        AtomicReadFileACK,
                        before_send=distinct,
                    )
            except (ValueError, TimeoutError, OSError) as exc:
                raise ValueError(
                    f"Backup File {file_id} read failed at byte offset {offset}: "
                    + (str(exc) or type(exc).__name__)
                ) from exc
            access = reply.accessMethod.streamAccess
            if access is None or int(access.fileStartPosition) != offset:
                raise ValueError("Application File reply has an unexpected stream position.")
            data = bytes(access.fileData)
            if len(data) > chunk or len(result) + len(data) > MAX_FILE_BYTES:
                raise ValueError("Application File exceeds its bounded capture profile.")
            if check_progress is not None:
                await check_progress(offset, data, bool(reply.endOfFile))
            if extra is not None and (data or reply.endOfFile and result):
                extra.update(
                    verified=True,
                    bytes=len(data),
                    payload_sha256=hashlib.sha256(data).hexdigest(),
                )
            result.extend(data)
            if reply.endOfFile:
                if not result:
                    raise ValueError("Application backup File is empty.")
                return bytes(result)
            if not data:
                raise ValueError("Application File made no progress before EOF.")
        raise ValueError("Application File exceeded its chunk budget.")

    async def write(
        self,
        session,
        file_id,
        data,
        *,
        before_send,
        chunk=384,
        paced=False,
        prefix_probe=None,
        repair_pacing=False,
        slow_routed=False,
    ):
        if type(slow_routed) is not bool or (slow_routed and (not paced or repair_pacing)):
            raise ValueError("Select slower spacing only for a paced application transfer.")
        if type(repair_pacing) is not bool or (repair_pacing and (not paced or prefix_probe)):
            raise ValueError("A repair requires a paced stream with every block acknowledged.")
        if prefix_probe is not None and (not paced or self.block_reply_timeout is None):
            raise ValueError(
                "Prefix verification requires reviewed pacing and a block reply limit."
            )
        if prefix_probe is not None and prefix_probe.deliver and not slow_routed:
            raise ValueError("A proven absent block requires reviewed slow pacing.")
        if type(paced) is not bool or (paced and file_id != 3):
            raise ValueError("Block pacing requires a reviewed application stream.")
        if file_id not in self.writable_files:
            raise ValueError("File is outside the reviewed application scope.")
        if not isinstance(data, bytes) or not 1 <= len(data) <= MAX_FILE_BYTES:
            raise ValueError("Application payload exceeds the File transfer profile.")
        if type(chunk) is not int or not 32 <= chunk <= 384:
            raise ValueError("Application write chunk exceeds its unsegmented profile.")
        proof = None
        for offset in range(0, len(data), chunk):
            payload = data[offset : offset + chunk]

            def block_request(offset=offset, payload=payload):
                return AtomicWriteFileRequest(
                    fileIdentifier=(10, file_id),
                    accessMethod=AtomicWriteFileRequestAccessMethodChoice(
                        streamAccess=AtomicWriteFileRequestAccessMethodChoiceStreamAccess(
                            fileStartPosition=offset,
                            fileData=payload,
                        )
                    ),
                )

            def dispatch(packet, offset=offset, payload=payload, proof=proof, gap=None):
                if proof and proof["offset"] == 0 and offset == chunk:
                    prefix_probe.before_delivery(session, proof["invoke_id"], packet)
                before_send(
                    {
                        "file": file_id,
                        "offset": offset,
                        "bytes": len(payload),
                        "payload_sha256": hashlib.sha256(payload).hexdigest(),
                        **({"absent_block_readback": gap} if gap else {}),
                        **(
                            {"previous_block_readback": proof}
                            if proof and not proof.get("absent") and proof["length"] == offset
                            else {}
                        ),
                    },
                    packet,
                )

            # The final block and all blocks following a probe require an ACK.
            # A first-block probe can confirm delivery, never authorize a retry.
            eligible = (
                prefix_probe is not None
                and proof is None
                and offset < len(data) - chunk
                and (offset > 0 or prefix_probe.first)
            )
            request = block_request()
            started = (
                asyncio.get_running_loop().time() if eligible and prefix_probe.deliver else None
            )
            try:
                reply = await self.exchange(
                    session,
                    request,
                    AtomicWriteFileACK,
                    before_send=dispatch,
                    **({"track_block": True} if eligible else {}),
                )
            except MissingBlockReply as exc:
                if not eligible:
                    raise
                proof = await prefix_probe.confirm(
                    session, data, offset, chunk, request.apduInvokeID, started=started
                )
                absent = proof.get("absent") is True
                length = offset if absent else offset + chunk
                if (
                    (absent and (offset == 0 or not prefix_probe.deliver))
                    or proof["length"] != length
                    or proof["sha256"] != hashlib.sha256(data[:length]).hexdigest()
                ):
                    raise ValueError(
                        "File 3 prefix confirmation does not match the next offset."
                    ) from exc
                if absent:
                    # A new request is permitted only for a proven gap. Record it
                    # before send. No missing-reply handling on this or later blocks.
                    def delivery(packet, prior=request.apduInvokeID, proof=proof, record=dispatch):
                        prefix_probe.before_delivery(session, prior, packet)
                        record(packet, proof=None, gap=proof)

                    reply = await self.exchange(
                        session, block_request(), AtomicWriteFileACK, before_send=delivery
                    )
                    if reply.fileStartRecord is not None or reply.fileStartPosition != offset:
                        raise ValueError(
                            "The absent block delivery ACK has the wrong offset."
                        ) from exc
            else:
                if reply.fileStartRecord is not None or reply.fileStartPosition != offset:
                    raise ValueError("Application write ACK does not confirm its reviewed offset.")
            if paced and offset + len(payload) < len(data):
                # Leave room for other stations between acknowledged requests.
                # The next exchange still guards the route and invokes its own dispatch.
                pause = SLOW_ROUTED_BLOCK_PAUSE if slow_routed else ROUTED_BLOCK_PAUSE
                await asyncio.sleep(REPAIR_BLOCK_PAUSE if repair_pacing else pause)
        return {
            "file": file_id,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            **({"block_readback": proof, "all_block_acks_received": False} if proof else {}),
        }
