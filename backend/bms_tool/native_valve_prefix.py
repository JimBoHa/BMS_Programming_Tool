"""Confirm an unanswered interior File 3 block in a single ongoing valve transfer.

No retry, new restore or cross-session continuation. The next dispatch includes
the proof in its existing durable event, before any additional bytes can leave.
"""

import asyncio

from bacpypes3.basetypes import DeviceStatus

from .application_files import ROUTED_BLOCK_PAUSE, SLOW_ROUTED_BLOCK_PAUSE
from .moi_identity import seal, sha
from .property_evidence import PropertyEvidence

PROFILE = "routed-valve-prefix/1"
PROBE_SECONDS = 45
MIN_RESTORE_TIMEOUT = 120


def policy():
    return {
        "profile": PROFILE,
        "max_missing_replies": 1,
        "prefix_reads": 2,
        "file": 3,
        "first_and_final_ack_required": True,
        "repeat_write": False,
        "probe_seconds": PROBE_SECONDS,
        "minimum_restore_timeout": MIN_RESTORE_TIMEOUT,
    }


def confirm_option(body, confirmed):
    flag = body.get("valve_request", {}).get("verify_missing_block", False)
    chosen = body["compilation"].get("block_readback_policy")
    if flag is not confirmed or chosen != (policy() if flag else None):
        raise ValueError("Confirm the exact block readback policy from the reviewed transfer.")


class PrefixProbe:
    def __init__(self, native, intent):
        self.native = native
        self.intent = intent
        self.used = False
        confirm_option(intent, intent.get("block_readback_confirmed", False))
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

    async def state(self, session, length):
        self.guard(session)
        read = self.native.path._read
        device = self.intent["identity"]["device"]
        stamp = self.intent["compilation"]["observation"]["last_restore_time"]
        if (
            await self.native.instances._identity(session, "device,4194303")
            != self.intent["identity"]
            or str(await read(session, device, "last-restore-time")) != stamp
            or int(await read(session, device, "backup-failure-timeout")) < MIN_RESTORE_TIMEOUT
            or int(await read(session, "file,3", "file-size")) != length
            or int(await read(session, device, "system-status")) != DeviceStatus.downloadInProgress
        ):
            raise ValueError("Controller, restore state or File 3 prefix length changed.")
        self.guard(session)

    async def confirm(self, session, data, offset, chunk, invoke_id):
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
            or not 0 < offset < length < len(data)
            or type(invoke_id) is not int
            or not 0 <= invoke_id <= 255
            or not events
            or events[-1]["detail"].get("invoke_id") != invoke_id
            or any("previous_block_readback" in event["detail"] for event in events)
            or prefix_layout(self.native, intent, events, data) != (chunk, {offset, length})
        ):
            raise ValueError("Unanswered block does not match the active dispatch journal.")
        # No fresh operation timer and no independent write authority. A missing
        # read, disagreement, cancellation or deadline ends the current transfer.
        async with asyncio.timeout(PROBE_SECONDS):
            await self.state(session, length)
            for _ in range(2):
                seen = await self.native.files.read(session, 3, chunk=chunk)
                if seen != data[:length]:
                    raise ValueError("Live File 3 does not match the entire dispatched prefix.")
                await self.state(session, length)
        if record != get(intent["id"]):
            raise ValueError("Transfer journal changed while reading File 3.")
        self.guard(session)
        return {
            "profile": PROFILE,
            "file": 3,
            "offset": offset,
            "bytes": chunk,
            "invoke_id": invoke_id,
            "ack_received": False,
            "verified_prefix_reads": 2,
            "length": length,
            "sha256": sha(seen),
            "last_dispatch_sha256": seal(events[-1]),
        }
