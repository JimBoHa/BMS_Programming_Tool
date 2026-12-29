"""Confirm one unanswered File 3 block in a single ongoing valve transfer.

The original policy only accepts a proven delivery. A separate explicit policy
also allows one new request for a proven gap in the same active transfer.
The next durable dispatch records the evidence before any bytes can leave.
"""

import asyncio

from bacpypes3.basetypes import DeviceStatus

from .application_files import ROUTED_BLOCK_PAUSE, SLOW_ROUTED_BLOCK_PAUSE
from .moi_identity import seal, sha
from .property_evidence import PropertyEvidence

PROFILE = "routed-valve-prefix/1"
DELIVERY_PROFILE = "routed-valve-prefix/2"
PROGRESS_PROFILE = "routed-valve-prefix/3"
FIRST_PROFILE = "routed-valve-prefix/4"
PROBE_SECONDS = 45
DELIVERY_SECONDS = 85
MAX_PROGRESS_SECONDS = 300
CHECK_BYTES = 12 * 1024
MIN_RESTORE_TIMEOUT = 120


def policy(deliver=False, progress=False, first=False):
    if first:
        if not progress:
            raise ValueError("The first block check requires bounded progress reads.")
        return {
            **policy(deliver, progress),
            "profile": FIRST_PROFILE,
            "first_and_final_ack_required": False,
            "final_ack_required": True,
            "first_block_present_only": True,
            "first_block_probe_seconds": DELIVERY_SECONDS,
        }
    if progress:
        if not deliver:
            raise ValueError("Progress checks require reviewed absent block handling.")
        return {
            **policy(True),
            "profile": PROGRESS_PROFILE,
            "probe_seconds": MAX_PROGRESS_SECONDS,
            "max_interval_seconds": DELIVERY_SECONDS,
            "check_interval_bytes": CHECK_BYTES,
        }
    return {
        "profile": DELIVERY_PROFILE if deliver else PROFILE,
        "max_missing_replies": 1,
        "prefix_reads": 2,
        "file": 3,
        "first_and_final_ack_required": True,
        "repeat_write": deliver,
        "probe_seconds": DELIVERY_SECONDS if deliver else PROBE_SECONDS,
        **(
            {
                "only_if_absent": True,
                "max_new_requests": 1,
                "new_offset_ack_required": True,
                "budget_from_original_request": True,
            }
            if deliver
            else {}
        ),
        "minimum_restore_timeout": MIN_RESTORE_TIMEOUT,
    }


def confirm_option(body, confirmed, deliver=False, progress=False, first=False):
    request = body.get("valve_request", {})
    flag = request.get("verify_missing_block", False)
    chosen = body["compilation"].get("block_readback_policy")
    if (
        type(confirmed) is not bool
        or type(deliver) is not bool
        or type(progress) is not bool
        or type(first) is not bool
        or (first and not progress)
        or request.get("verify_first_block", False) is not first
        or (progress and not deliver)
        or request.get("check_prefix_progress", False) is not progress
        or flag is not confirmed
        or request.get("deliver_absent_block", False) is not deliver
        or (deliver and (not flag or request.get("slow_routed_transfer") is not True))
        or chosen != (policy(deliver, progress, first) if flag else None)
    ):
        raise ValueError("Confirm the exact block readback policy from the reviewed transfer.")


def check_gap(native, intent, previous, block, payload, sent, chunk):
    """Account for one unreceived dispatch without counting its bytes twice."""
    probe = PrefixProbe(native, intent)
    offset = sent - chunk
    prior = previous["detail"].get("invoke_id")
    current = block.get("invoke_id")
    if (
        intent.get("absent_block_confirmed") is not True
        or not 0 < offset < sent < len(payload)
        or type(prior) is not int
        or not 0 <= prior <= 255
        or type(current) is not int
        or not 0 <= current <= 255
        or current == prior
        or previous["detail"].get("offset") != offset
        or block.get("offset") != offset
        or block["absent_block_readback"]
        != {
            "profile": probe.profile,
            "file": 3,
            "offset": offset,
            "bytes": chunk,
            "invoke_id": prior,
            "ack_received": False,
            "verified_prefix_reads": 2,
            "length": offset,
            "sha256": sha(payload[:offset]),
            "last_dispatch_sha256": seal(previous),
            "absent": True,
        }
    ):
        raise ValueError("Absent block evidence does not match the original request.")
    return offset


class PrefixProbe:
    def __init__(self, native, intent):
        self.native = native
        self.intent = intent
        self.used = False
        self.deliver = intent.get("absent_block_confirmed", False)
        self.progress = intent.get("prefix_progress_confirmed", False)
        self.first = intent.get("first_block_confirmed", False)
        confirm_option(
            intent,
            intent.get("block_readback_confirmed", False),
            self.deliver,
            self.progress,
            self.first,
        )
        self.profile = policy(self.deliver, self.progress, self.first)["profile"]
        graph = intent["compilation"]
        from .native_inline_grouped import confirm_spacing

        slow = intent.get("slow_routed_confirmed", False)
        confirm_spacing(intent, slow)
        if (
            intent.get("block_readback_confirmed") is not True
            or intent.get("change_kind") != "inline-grouped-valve"
            or intent.get("valve_connection_confirmed") is not True
            or intent.get("application_transfer_confirmed") is not True
            or not intent["target"].get("dnet")
            or not intent["target"].get("router")
            or graph.get("routed_block_pause_seconds")
            != (SLOW_ROUTED_BLOCK_PAUSE if slow else ROUTED_BLOCK_PAUSE)
            or graph.get("routed_valve_reads") is not True
            or graph.get("parallel_fan") is not True
            or graph.get("controls_outputs") is not True
            or not graph.get("observation", {}).get("last_restore_time")
        ):
            raise ValueError("Block readback requires a reviewed routed parallel valve transfer.")

    def guard(self, session):
        PropertyEvidence(self.native.path).guard(session)
        target = self.intent["target"]
        if (
            str(session["target"]) != target["address"]
            or session.get("evidence_router") != target["router"]
            or session.get("ignored_router_packets", 0)
            or session.get("config") != self.intent["connector_config"]
        ):
            raise ValueError("The route changed during the File 3 prefix check.")

    async def state(self, session, allowed):
        self.guard(session)
        read = self.native.path._read
        device = self.intent["identity"]["device"]
        stamp = self.intent["compilation"]["observation"]["last_restore_time"]
        if (
            await self.native.instances._identity(session, "device,4194303")
            != self.intent["identity"]
            or str(await read(session, device, "last-restore-time")) != stamp
            or int(await read(session, device, "backup-failure-timeout")) < MIN_RESTORE_TIMEOUT
            or int(await read(session, device, "system-status")) != DeviceStatus.downloadInProgress
            or (length := int(await read(session, "file,3", "file-size"))) not in allowed
        ):
            raise ValueError("Controller, restore state or File 3 prefix length changed.")
        self.guard(session)
        return length

    async def checked_reads(self, session, data, offset, chunk, started, record):
        """Keep a slow read bounded by both the original request and verified File 3 state."""
        loop = asyncio.get_running_loop()
        stop = started + MAX_PROGRESS_SECONDS
        interval = asyncio.timeout_at(min(stop, started + DELIVERY_SECONDS))
        journal = self.native.storage.receipt

        async def check(allowed):
            # A file-size ReadProperty participates in the current restore. Never
            # extend an expired interval, nor start a new restore to get more time.
            before = loop.time()
            if before >= interval.when():
                raise TimeoutError("Staged File 3 progress check expired.")
            size = await self.state(session, allowed)
            if journal(self.intent["id"]) != record:
                raise ValueError("Transfer journal changed during File 3 progress checks.")
            if loop.time() >= interval.when():
                raise TimeoutError("Staged File 3 progress check expired.")
            interval.reschedule(min(stop, before + DELIVERY_SECONDS))
            return size

        async def progress(position, block, eof):
            end = position + len(block)
            if end > size or block != data[position:end] or (eof and end != size):
                raise ValueError("Staged File 3 changed during the prefix read.")
            if end < size and end // CHECK_BYTES > position // CHECK_BYTES:
                await check((size,))

        async with interval:
            size = await check((offset, offset + chunk))
            for _ in range(2):
                seen = await self.native.files.read(
                    session, 3, chunk=chunk, check_progress=progress
                )
                if seen != data[:size]:
                    raise ValueError("Live File 3 does not match the entire dispatched prefix.")
                await check((size,))
        return size, seen, interval.when()

    async def confirm(self, session, data, offset, chunk, invoke_id, *, started):
        from .native_interrupted_restore import prefix_layout

        if self.used:
            raise ValueError("A second missing write reply must stop the transfer.")
        self.used = True
        intent = self.intent
        get = self.native.storage.receipt
        record = get(intent["id"])
        events = record["events"]
        length = offset + chunk
        if (
            record["intent"] != intent
            or not record["pending"]
            or record["result"] is not None
            or not 0 <= offset < length < len(data)
            or (offset == 0 and (not self.first or len(events) != 5))
            or type(invoke_id) is not int
            or not 0 <= invoke_id <= 255
            or not events
            or events[-1]["detail"].get("invoke_id") != invoke_id
            or any("previous_block_readback" in event["detail"] for event in events)
            or prefix_layout(self.native, intent, events, data) != (chunk, {offset, length} - {0})
        ):
            raise ValueError("Unanswered block does not match the active dispatch journal.")
        # No fresh operation timer and no independent write authority. A missing
        # read, disagreement, cancellation or deadline ends the current transfer.
        if offset == 0:
            # Empty File 3 is ambiguous during initialization. Only a completely
            # staged first block can be proved, with one deadline from dispatch.
            self.deadline = started + DELIVERY_SECONDS
            async with asyncio.timeout_at(self.deadline):
                await self.state(session, (length,))
                for _ in range(2):
                    seen = await self.native.files.read(session, 3, chunk=chunk)
                    if seen != data[:length]:
                        raise ValueError("The staged first block differs from the reviewed bytes.")
                    await self.state(session, (length,))
        elif self.progress:
            length, seen, self.deadline = await self.checked_reads(
                session, data, offset, chunk, started, record
            )
        else:
            budget = (
                asyncio.timeout_at(started + DELIVERY_SECONDS)
                if self.deliver
                else asyncio.timeout(PROBE_SECONDS)
            )
            async with budget:
                length = await self.state(session, (offset, length) if self.deliver else (length,))
                for _ in range(2):
                    seen = await self.native.files.read(session, 3, chunk=chunk)
                    if seen != data[:length]:
                        raise ValueError("Live File 3 does not match the entire dispatched prefix.")
                    await self.state(session, (length,))
            if self.deliver:
                self.deadline = started + DELIVERY_SECONDS
        if record != get(intent["id"]):
            raise ValueError("Transfer journal changed while reading File 3.")
        self.guard(session)
        if self.deliver:
            self.record = record
        return {
            "profile": self.profile,
            "file": 3,
            "offset": offset,
            "bytes": chunk,
            "invoke_id": invoke_id,
            "ack_received": False,
            "verified_prefix_reads": 2,
            "length": length,
            "sha256": sha(seen),
            "last_dispatch_sha256": seal(events[-1]),
            **({"absent": length == offset} if self.deliver else {}),
        }

    def before_delivery(self, session, original, packet):
        self.guard(session)
        if (
            not self.deliver
            or not self.used
            or packet.apduInvokeID == original
            or self.native.storage.receipt(self.intent["id"]) != self.record
            or asyncio.get_running_loop().time() >= self.deadline
        ):
            raise ValueError("The proven gap no longer matches the active transfer.")
