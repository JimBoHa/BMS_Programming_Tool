"""Connected native application identity commissioning, without a vendor runtime."""

import asyncio
import copy
import secrets
import sqlite3
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

from bacpypes3.apdu import ReadPropertyACK, ReadPropertyRequest
from bacpypes3.primitivedata import ObjectIdentifier, Unsigned
from fastapi import APIRouter, Response
from pydantic import Field, SecretStr, StrictBool, field_validator, model_validator

from . import native_heating_flow_handoff as flow_hold
from . import native_inline_activation as inline_activation
from . import native_inline_draft as inline_draft
from . import native_inline_grouped as inline_grouped
from . import native_inline_grouped_readback as grouped_readback
from . import native_inline_grouped_valve as grouped_valve
from . import native_inline_heat_transfer as inline_heat
from . import native_inline_monitor_transfer as inline_monitor
from . import native_inline_shadow as inline_shadow
from . import native_inline_valve_observation as valve_observation
from . import native_parallel_cycle_copy as fan_copy
from . import native_parallel_history as fan_history
from . import native_parallel_totals as fan_totals
from . import native_preflight_reads as preflight
from . import native_valve_prefix as valve_prefix
from . import native_window_observation as window_observation
from .application_files import ApplicationFiles
from .application_preservation import verify_preservation
from .application_store import (
    PROFILE,
    ApplicationCredentials,
    ApplicationStore,
    evidence,
    native_storage_profile,
    private_write,
    utc,
)
from .device_details import DeviceDetailsRequest
from .device_instance import InstanceApply, InstanceCancel, InstancePreview, InstanceReconcile
from .instance_method import IDENTITY_FIELDS
from .mce_wire import VENDOR, MceWire, controller_info
from .models import StrictModel
from .moi_identity import MoiIdentity, controller_name, seal, sha
from .moi_parameters import ParameterApplication
from .native_backup_records import BackupInspectionSource, NativeBackupRecords
from .native_binary_terminal_recovery import NativeBinaryTerminalRecovery
from .native_binary_terminal_recovery_transfer import BinaryTerminalRecoveryPreview
from .native_binary_terminal_recovery_transfer import (
    recovery_origin as binary_terminal_recovery_origin,
)
from .native_binary_terminal_recovery_transfer import (
    validate_plan as validate_binary_terminal_recovery_plan,
)
from .native_boolean_recovery import PROFILE as BOOLEAN_RECOVERY_PROFILE
from .native_boolean_recovery import NativeBooleanRecovery
from .native_boolean_transfer import PROFILE as BOOLEAN_DEFAULT_PROFILE
from .native_boolean_transfer import SCOPE as BOOLEAN_DEFAULT_SCOPE
from .native_boolean_transfer import (
    BooleanTransferPreview,
    compile_boolean_default,
    verify_boolean_preservation,
)
from .native_connection_transfer import PROFILE as CONNECTION_PROFILE
from .native_connection_transfer import SCOPE as CONNECTION_SCOPE
from .native_connection_transfer import (
    ConnectionTransferApply,
    ConnectionTransferPreview,
    NativeConnectionOperations,
    compile_connection,
    validate_connection_evidence,
    verify_connection_preservation,
)
from .native_counter_readback import SavedCounterMismatch, inspect_elapsed
from .native_default_batch import BatchPreview
from .native_default_batch_evidence import BatchEvidenceExport, NativeDefaultBatchEvidence
from .native_default_batch_recovery import NativeDefaultBatchRecovery
from .native_default_batch_recovery_transfer import PROFILE as BATCH_RECOVERY_PROFILE
from .native_default_batch_recovery_transfer import recovery_origin as batch_recovery_origin
from .native_default_batch_recovery_transfer import validate_plan as validate_batch_recovery_plan
from .native_default_batch_result_match import NativeDefaultBatchResultMatch
from .native_default_batch_transfer import (
    PROFILE as BATCH_PROFILE,
)
from .native_default_batch_transfer import (
    SCOPE as BATCH_SCOPE,
)
from .native_default_batch_transfer import (
    BatchTransferApply,
    BatchTransferPreview,
    compile_batch_defaults,
    validate_batch_evidence,
    verify_batch_preservation,
)
from .native_default_recovery import PROFILE as RECOVERY_PROFILE
from .native_default_recovery import DefaultRecoveryPrepare, NativeDefaultRecovery
from .native_default_transfer import (
    PROFILE as DEFAULT_PROFILE,
)
from .native_default_transfer import (
    SCOPE as DEFAULT_SCOPE,
)
from .native_default_transfer import (
    DefaultTransferApply,
    DefaultTransferPreview,
    compile_default,
    verify_default_preservation,
)
from .native_default_wire import CombinedPreview
from .native_default_wire_transfer import PROFILE as COMBINED_PROFILE
from .native_default_wire_transfer import SCOPE as COMBINED_SCOPE
from .native_default_wire_transfer import (
    CombinedTransferApply,
    CombinedTransferPreview,
    compile_combined,
    verify_combined_preservation,
)
from .native_default_wire_transfer import (
    validate_evidence as validate_combined_evidence,
)
from .native_encoded_analog_recovery import NativeEncodedAnalogRecovery
from .native_encoded_analog_recovery_transfer import EncodedAnalogRecoveryPreview
from .native_encoded_analog_recovery_transfer import (
    recovery_origin as encoded_analog_recovery_origin,
)
from .native_encoded_analog_recovery_transfer import (
    validate_plan as validate_encoded_analog_recovery_plan,
)
from .native_enum_recovery import PROFILE as ENUM_RECOVERY_PROFILE
from .native_enum_recovery import NativeEnumRecovery
from .native_enum_transfer import PROFILE as ENUM_DEFAULT_PROFILE
from .native_enum_transfer import SCOPE as ENUM_DEFAULT_SCOPE
from .native_enum_transfer import (
    EnumTransferPreview,
    compile_enum_default,
    verify_enum_preservation,
)
from .native_execution_order import OrderPreview
from .native_historical_wire_recovery import PROFILE as HISTORICAL_WIRE_RECOVERY_PROFILE
from .native_historical_wire_recovery import NativeHistoricalWireRecovery
from .native_input_transfer import NativeInputOperations
from .native_inputs import (
    TERMINAL_PROFILE,
    InputApply,
    InputCopy,
    InputLocalSource,
    InputPreview,
    InputSupport,
    compile_input,
    input_operation_profile,
    verify_input_preservation,
)
from .native_instance_recovery import PROFILE as INSTANCE_RECOVERY_PROFILE
from .native_instance_recovery import NativeInstanceRecovery
from .native_name_recovery import PROFILE as NAME_RECOVERY_PROFILE
from .native_name_recovery import NativeNameRecovery
from .native_order_recovery_transfer import PROFILE as ORDER_RECOVERY_PROFILE
from .native_order_recovery_transfer import recorded_parent as order_recovery_parent
from .native_order_recovery_transfer import recovery_origin as order_recovery_origin
from .native_order_recovery_transfer import validate_plan as validate_order_recovery_plan
from .native_order_recovery_transfer import validate_recorded_lineage as validate_order_lineage
from .native_order_transfer import PROFILE as ORDER_PROFILE
from .native_order_transfer import SCOPE as ORDER_SCOPE
from .native_order_transfer import (
    NativeOrderOperations,
    OrderTransferApply,
    OrderTransferPreview,
    compile_order,
    validate_order_evidence,
    verify_order_preservation,
)
from .native_parameter_qualification import qualify_parameter_additions
from .native_point_name_recovery import PROFILE as POINT_NAME_RECOVERY_PROFILE
from .native_point_name_recovery import NativePointNameRecovery
from .native_point_names import PROFILE as POINT_NAME_PROFILE
from .native_point_names import SCOPE as POINT_NAME_SCOPE
from .native_point_names import (
    PointNameApply,
    PointNameCompiler,
    PointNameEdit,
    PointNamePreview,
    PointNameSource,
    compile_point_name,
    verify_point_name_preservation,
)
from .native_runtime_calibration import read_runtime_calibration
from .native_snapshot_restore import PROFILE as SNAPSHOT_RESTORE_PROFILE
from .native_snapshot_restore import SCOPE as SNAPSHOT_RESTORE_SCOPE
from .native_snapshot_restore import RestoreExport, RestoreSource, qualify_restore_counters
from .native_snapshot_restore import reconstruct as reconstruct_snapshot_restore
from .native_snapshot_restore import reconstruct_intent as reconstruct_snapshot_restore_intent
from .native_snapshot_restore import verify_restore as verify_snapshot_restore
from .native_snapshot_restore_transfer import (
    NativeSnapshotRestoreOperations,
    RestoreApply,
    RestorePreview,
)
from .native_terminal_recovery import NativeTerminalRecovery
from .native_terminal_recovery_transfer import TerminalRecoveryPreview
from .native_terminal_recovery_transfer import recovery_origin as terminal_recovery_origin
from .native_terminal_recovery_transfer import validate_plan as validate_terminal_recovery_plan
from .native_wire_compiler import EffectiveWirePreview
from .native_wire_recovery import PROFILE as WIRE_RECOVERY_PROFILE
from .native_wire_transfer import PROFILE as WIRE_PROFILE
from .native_wire_transfer import SCOPE as WIRE_SCOPE
from .native_wire_transfer import (
    WireTransferApply,
    WireTransferPreview,
    compile_wire,
    validate_wire_evidence,
    verify_wire_preservation,
)
from .property_evidence import PropertyEvidence

# A routed native backup consists of many separately acknowledged File chunks.
# Allow a fresh backup to finish inside the review window on slower trunks, and
# reserve a separate operation budget for backup + transfer + verified readback.
# Per-request deadlines, single dispatch and the pre-restore expiry guard remain.
INLINE_OPERATIONS = {
    op.KIND: op
    for op in (inline_monitor, inline_shadow, inline_activation, inline_grouped, grouped_valve)
}

PLAN_SECONDS = 15 * 60
OPERATION_SECONDS = 30 * 60
# Objects-only restore acknowledges before application storage is ready.
RESTORE_PREPARATION_SECONDS = 5.0
# End-restore acknowledges storage before a controller necessarily answers
# property reads. Poll only reads; never repeat a restore or application block.
RESTORE_READINESS_SECONDS = 60.0
RESTORE_READINESS_INTERVAL = 2.0
SCOPE = (
    "Edit the connected controller application Device identity. Capture the original application "
    "and parameter files; merge fresh saved parameters; transfer only the application File; "
    "then verify the Device identity and application readback at the same physical station. "
    "Backup capture and application readback enter and end controller backup mode."
)


def backup_effects():
    """Declare possible services for backup phases, not actual dispatch evidence."""
    return {
        "profile": "jci-native-backup-effects/1",
        "scope": "application capture and readback backup phase",
        "declaration": "possible-services",
        "state_service": "ReinitializeDevice",
        "possible_state_commands": ["start-backup", "end-backup"],
        "file_reads": [11, 12, 3],
        "writes_application": False,
    }


def _confirmed_restore(receipt):
    stages = [event["stage"] for event in receipt["events"]]
    return (
        stages.count("application-file-acknowledged") == 1
        and stages.count("ack-end-restore") == 1
        and stages.index("application-file-acknowledged") < stages.index("ack-end-restore")
    )


class NativeReadback(InstanceReconcile):
    recover_missing_file_reply: StrictBool = False
    max_extra_file_reads: int = Field(default=1, strict=True, ge=1, le=3)

    @model_validator(mode="after")
    def require_recovery_request(self):
        if self.max_extra_file_reads > 1 and not self.recover_missing_file_reply:
            raise ValueError("Enable missing file reply recovery before increasing its limit.")
        return self


class NativeCapture(DeviceDetailsRequest):
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")


class NativeBackupCapture(NativeCapture):
    """Opt in for this backup only. I/O operations also use NativeCapture."""

    recover_missing_backup_reads: StrictBool = False


class NativePreview(InstancePreview):
    capture_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    new_name: str | None = Field(default=None, strict=True, max_length=128)

    @field_validator("new_name")
    @classmethod
    def valid_name(cls, value):
        return controller_name(value) if value is not None else None


class NativeApply(InstanceApply):
    application_transfer_confirmed: StrictBool
    name_change_confirmed: StrictBool = False


class NativeNameRecoveryPreview(NativePreview):
    new_name: str = Field(strict=True, max_length=128)
    snapshot_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    recovery_parent_receipt: str = Field(pattern=r"^[0-9a-f]{32}$")
    recovery_origin_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class NativeInstanceRecoveryPreview(NativePreview):
    new_name: None = None
    snapshot_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    recovery_parent_receipt: str = Field(pattern=r"^[0-9a-f]{32}$")
    recovery_origin_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class NativeCredentials(StrictModel):
    backup: SecretStr
    restore: SecretStr


class NativeApplications(
    NativeSnapshotRestoreOperations,
    NativeOrderOperations,
    NativeConnectionOperations,
    NativeInputOperations,
):
    id = "mce-native-application"

    def __init__(
        self,
        bacnet,
        store,
        instances,
        *,
        operation_timeout=OPERATION_SECONDS,
        request_timeout=4,
        block_reply_timeout=None,
        restore_reply_timeout=None,
        gap=0.02,
    ):
        self.bacnet, self.store, self.instances = bacnet, store, instances
        self.path = instances.path
        self.files = ApplicationFiles(
            self.path,
            writable_files={3},
            timeout=request_timeout,
            gap=gap,
            block_reply_timeout=block_reply_timeout,
            restore_reply_timeout=restore_reply_timeout,
        )
        self.wire = MceWire(self.path)
        self.wire.transport.timeout = request_timeout
        self.storage = ApplicationStore(store)
        self.default_recovery = NativeDefaultRecovery(NativeBackupRecords(self.storage))
        self.boolean_recovery = NativeBooleanRecovery(NativeBackupRecords(self.storage))
        self.enum_recovery = NativeEnumRecovery(NativeBackupRecords(self.storage))
        self.default_batch_recovery = NativeDefaultBatchRecovery(NativeBackupRecords(self.storage))
        self.wire_recovery = NativeHistoricalWireRecovery(NativeBackupRecords(self.storage))
        self.name_recovery = NativeNameRecovery(NativeBackupRecords(self.storage), self.compile)
        self.point_name_recovery = NativePointNameRecovery(NativeBackupRecords(self.storage))
        self.instance_recovery = NativeInstanceRecovery(
            NativeBackupRecords(self.storage), self.compile
        )
        self.credentials = ApplicationCredentials(store.directory)
        self.operation_timeout = operation_timeout
        self.active, self.plans, self.cancelled = None, OrderedDict(), set()

    def status(self):
        receipts = self.storage.receipts(include_events=False)
        return {
            "profile": PROFILE,
            "connected": self.bacnet.status()["connected"],
            "credentials_configured": self.credentials.configured(),
            "vendor_runtime_required": False,
            "scope": SCOPE,
            "point_name_transfer_profile": POINT_NAME_PROFILE,
            "point_name_transfer_scope": POINT_NAME_SCOPE,
            "default_transfer_profile": DEFAULT_PROFILE,
            "default_transfer_scope": DEFAULT_SCOPE,
            "real_default_recovery_profile": RECOVERY_PROFILE,
            "boolean_default_recovery_profile": BOOLEAN_RECOVERY_PROFILE,
            "enum_default_recovery_profile": ENUM_RECOVERY_PROFILE,
            "wire_source_recovery_profile": WIRE_RECOVERY_PROFILE,
            "historical_wire_pin_recovery_profile": HISTORICAL_WIRE_RECOVERY_PROFILE,
            "controller_name_recovery_profile": NAME_RECOVERY_PROFILE,
            "point_name_recovery_profile": POINT_NAME_RECOVERY_PROFILE,
            "controller_instance_recovery_profile": INSTANCE_RECOVERY_PROFILE,
            "boolean_default_transfer_profile": BOOLEAN_DEFAULT_PROFILE,
            "boolean_default_transfer_scope": BOOLEAN_DEFAULT_SCOPE,
            "enum_default_transfer_profile": ENUM_DEFAULT_PROFILE,
            "enum_default_transfer_scope": ENUM_DEFAULT_SCOPE,
            "wire_source_transfer_profile": WIRE_PROFILE,
            "wire_source_transfer_scope": WIRE_SCOPE,
            "default_batch_transfer_profile": BATCH_PROFILE,
            "default_batch_recovery_transfer_profile": BATCH_RECOVERY_PROFILE,
            "default_batch_transfer_scope": BATCH_SCOPE,
            "default_wire_transfer_profile": COMBINED_PROFILE,
            "default_wire_transfer_scope": COMBINED_SCOPE,
            "execution_order_transfer_profile": ORDER_PROFILE,
            "execution_order_transfer_scope": ORDER_SCOPE,
            "execution_order_recovery_transfer_profile": ORDER_RECOVERY_PROFILE,
            "retained_application_restore_profile": SNAPSHOT_RESTORE_PROFILE,
            "retained_application_restore_scope": SNAPSHOT_RESTORE_SCOPE,
            "matching_connection_transfer_profile": CONNECTION_PROFILE,
            "matching_connection_transfer_scope": CONNECTION_SCOPE,
            "backup_effects": backup_effects(),
            "storage": native_storage_profile(),
            "limits": {
                "operation_seconds": self.operation_timeout,
                "review_seconds": PLAN_SECONDS,
                "request_seconds": self.files.timeout,
                "application_block_reply_seconds": self.files.block_reply_timeout
                or self.files.timeout,
                "restore_reply_seconds": self.files.restore_reply_timeout or self.files.timeout,
                "restore_readiness_seconds": RESTORE_READINESS_SECONDS,
                "restore_readiness_interval_seconds": RESTORE_READINESS_INTERVAL,
            },
            "active": (
                {k: v for k, v in self.active.items() if k != "task"} if self.active else None
            ),
            "receipts": [
                {
                    "id": r["intent"]["id"],
                    "target": r["intent"]["target"],
                    "old_instance": r["intent"]["old_instance"],
                    "new_instance": r["intent"]["new_instance"],
                    "change_kind": r["intent"].get("change_kind", "instance"),
                    "point_object_id": r["intent"].get("point_name_edit", {}).get("object_id"),
                    "old_name": r["intent"].get("old_name"),
                    "new_name": r["intent"].get("new_name"),
                    "default_edit": r["intent"].get("default_edit"),
                    **(
                        {
                            "restore_source": r["intent"].get("restore_source"),
                            "operation_profile": r["intent"].get("operation_profile"),
                        }
                        if r["intent"].get("change_kind") == "application-restore"
                        else {}
                    ),
                    **(
                        {
                            "recovery_profile": BATCH_RECOVERY_PROFILE,
                            "recovery_parent_receipt": r["intent"]
                            .get("recovery_origin", {})
                            .get("parent_receipt_id"),
                        }
                        if r["intent"].get("recovery_profile") == BATCH_RECOVERY_PROFILE
                        else {}
                    ),
                    **(
                        {
                            "recovery_profile": ORDER_RECOVERY_PROFILE,
                            "recovery_parent_receipt": order_recovery_parent(r["intent"]),
                        }
                        if r["intent"].get("recovery_profile") == ORDER_RECOVERY_PROFILE
                        else {}
                    ),
                    **(
                        {
                            "input_edit": r["intent"]["input_edit"],
                            "operation_profile": r["intent"].get("operation_profile"),
                            "identity": r["intent"]["identity"],
                        }
                        if r["intent"].get("change_kind") == "input"
                        else {}
                    ),
                    **(
                        {"wire_edit": r["intent"].get("wire_edit")}
                        if r["intent"].get("change_kind") == "wire-source"
                        else {}
                    ),
                    **(
                        {
                            "batch_edit": r["intent"].get("batch_edit"),
                            "operation_profile": r["intent"].get("operation_profile"),
                        }
                        if r["intent"].get("change_kind") == "default-batch"
                        else {}
                    ),
                    **(
                        {
                            "combined_edit": r["intent"].get("combined_edit"),
                            "operation_profile": r["intent"].get("operation_profile"),
                        }
                        if r["intent"].get("change_kind") == "default-wire"
                        else {}
                    ),
                    **(
                        {
                            "connection_edit": r["intent"].get("connection_edit"),
                            "operation_profile": r["intent"].get("operation_profile"),
                        }
                        if r["intent"].get("change_kind") == "connection"
                        else {}
                    ),
                    **(
                        {
                            "order_edit": r["intent"].get("order_edit"),
                            "operation_profile": r["intent"].get("operation_profile"),
                        }
                        if r["intent"].get("change_kind") == "execution-order"
                        else {}
                    ),
                    "status": (r.get("latest_readback") or r["result"] or r["intent"])["status"],
                    "pending": r["pending"],
                    "created_at": r["intent"]["created_at"],
                }
                for r in receipts
            ],
        }

    def has_other_pending(self, receipt_id):
        """Only a selected monitor return can retain its own station lock."""
        with self.store.connect() as db:
            pending = db.execute("SELECT id FROM application_transfers WHERE pending=1").fetchall()
        return len(pending) != 1 or pending[0][0] != receipt_id

    def has_pending(self):
        with self.store.connect() as db:
            return bool(
                db.execute("SELECT 1 FROM application_transfers WHERE pending=1 LIMIT 1").fetchone()
            )

    def cancel(self, operation_id):
        InstanceCancel(operation_id=operation_id)
        self.cancelled.add(operation_id)
        if len(self.cancelled) > 128:
            self.cancelled.pop()
        self.plans = OrderedDict(
            (k, p) for k, p in self.plans.items() if p["operation_id"] != operation_id
        )
        active = self.active is not None and self.active["operation_id"] == operation_id
        if active:
            self.active["task"].cancel()
        return {
            "cancel_requested": active,
            "note": "Cancellation cannot undo a dispatched application transfer.",
        }

    async def close(self):
        self.plans.clear()
        if self.active:
            task = self.active["task"]
            self.cancel(self.active["operation_id"])
            if task is not asyncio.current_task():
                await asyncio.gather(task, return_exceptions=True)

    @asynccontextmanager
    async def operation(self, operation_id, kind):
        if self.active or operation_id in self.cancelled:
            raise ValueError(
                "Native application operation is busy or cancelled; use a fresh operation ID."
            )
        self.active = {
            "operation_id": operation_id,
            "kind": kind,
            "phase": "preflight",
            "task": asyncio.current_task(),
        }
        deadline = None
        try:
            deadline = asyncio.timeout(self.operation_timeout)
            async with deadline:
                yield
        except asyncio.CancelledError as exc:
            raise ValueError(
                "Native operation cancelled. Consult retained transfer receipts before any further write."
                + (" " + str(exc) if str(exc) else "")
            ) from exc
        except TimeoutError as exc:
            detail = str(exc)
            if not detail and isinstance(exc.__cause__, asyncio.CancelledError):
                detail = str(exc.__cause__)
            raise ValueError(
                f"Native operation timed out. Last reported phase: {self.active['phase']}. "
                + (
                    "The overall operation time limit expired. "
                    if deadline is not None and deadline.expired()
                    else "The overall operation time limit did not expire. "
                )
                + "Consult retained transfer receipts before any further write."
                + (" " + detail if detail else "")
            ) from exc
        finally:
            self.active = None

    @staticmethod
    def target(options):
        return options.model_dump(include={"address", "router", "dnet"})

    def available(self, options):
        target = self.target(options)
        self.instances._available(target)
        self.storage.available(target)
        self.instances._endpoint(options, self.bacnet.require())

    def phase(self, phase):
        if self.active:
            self.active["phase"] = phase

    async def identity(self, session, device):
        identity = await self.instances._identity(session, device)
        if identity["vendor-identifier"] != VENDOR:
            raise ValueError(
                "This station does not expose the installed native application protocol family."
            )
        info = await controller_info(self.wire, session, device)
        if info["name"] != identity["object-name"]:
            raise ValueError("Native and standard controller identities disagree.")
        return identity, info

    async def capture_session(
        self, options, session, *, identity=None, file_recovery=None, file_recovery_limit=1
    ):
        self.storage.require_capture_capacity()
        self.phase("capturing original application and saved parameters")
        if identity is None:
            identity, info = await self.identity(session, options.device)
        else:
            info = await controller_info(self.wire, session, options.device)
        max_apdu = int(await self.path._read(session, options.device, "max-apdu-length-accepted"))
        if not 128 <= max_apdu <= 65535:
            raise ValueError("Unsupported application transfer APDU size.")
        chunk = min(416, max_apdu - 64)
        if str(await self.path._read(session, "file,3", "file-type")).lower() not in (
            ".moi",
            ".moz",
        ):
            raise ValueError("The native application File has an unsupported format.")
        secrets_config = self.credentials.get()
        files, started, cleanup_error, capture_error = {}, False, None, None
        try:
            await self.files.state(session, "start-backup", password=secrets_config["backup"])
            started = True
            for file_id in (11, 12, 3):
                self.phase(f"capturing backup File {file_id}")
                extra = {} if file_recovery is None else {"recovery": file_recovery}
                if file_recovery_limit != 1:
                    extra["recovery_limit"] = file_recovery_limit
                files[file_id] = await self.files.read(session, file_id, chunk=chunk, **extra)
        except (ValueError, TimeoutError, OSError, sqlite3.Error, asyncio.CancelledError) as exc:
            capture_error = exc
            raise
        finally:
            if started:
                self.phase("ending backup session")
                try:
                    await self.files.state(session, "end-backup")
                except (
                    ValueError,
                    TimeoutError,
                    OSError,
                    sqlite3.Error,
                    asyncio.CancelledError,
                ) as exc:
                    cleanup_error = str(exc) or "No backup completion reply"
                    if capture_error is not None:
                        message = (
                            "Native backup capture failed: "
                            + (str(capture_error) or type(capture_error).__name__)
                            + ". Ending the backup session was also not confirmed: "
                            + cleanup_error
                            + ". Check controller status and retained transfer receipts before another operation."
                        )
                        if isinstance(capture_error, asyncio.CancelledError):
                            raise asyncio.CancelledError(message) from capture_error
                        raise ValueError(message) from capture_error
        if cleanup_error:
            raise ValueError(
                "Original files read, but ending the backup session was not confirmed: "
                + cleanup_error
            )
        application, source_error = {}, None
        try:
            editor = MoiIdentity(files[3])
            application = editor.summary()
            if editor.instance != ObjectIdentifier(options.device)[1]:
                raise ValueError(
                    "Captured application identity differs from the responding controller."
                )
            if (
                application["model"] != identity["model-name"]
                or application["name"] != identity["object-name"]
            ):
                raise ValueError(
                    "Captured application model or name differs from the responding controller. An instance edit must not replace those settings."
                )
        except ValueError as exc:
            source_error = str(exc)
        closing_misses = []
        with window_observation.closing_identity(session, options.device, closing_misses):
            if await self.instances._identity(session, options.device) != identity:
                raise ValueError("Controller identity changed during native backup.")
        if closing_misses and session.get("ignored_router_packets", 0):
            raise ValueError("The selected route changed during backup identity recovery.")
        # Retain original bytes before attempting any compiler interpretation.
        receipt = self.storage.save(
            {
                "target": self.target(options),
                "device": options.device,
                "identity": identity,
                "native_info": info,
                **({"closing_identity_misses": closing_misses} if closing_misses else {}),
                "connector_config": session["config"],
                "application": application,
                "source_identity_matches": source_error is None,
                "source_identity_error": source_error,
                "read_only": False,
                "backup_effects": backup_effects(),
                "vendor_runtime_required": False,
            },
            files,
        )
        return receipt, files, min(384, max_apdu - 64)

    async def capture(self, **arguments):
        options = NativeBackupCapture(**arguments)
        async with self.operation(options.operation_id, "capture"):
            self.available(options)
            self.storage.require_capture_capacity()
            async with self.path._path(options) as session:
                PropertyEvidence.pin(session, options.router)
                extra = {}
                if options.recover_missing_backup_reads:
                    # This session belongs to one capture. Limit extra requests
                    # to metadata and one file block across the entire backup.
                    fields = (
                        "object-identifier",
                        *IDENTITY_FIELDS,
                        "system-status",
                        "max-apdu-length-accepted",
                    )
                    session["slow_identity_properties"] = frozenset(
                        {(options.device, key) for key in fields} | {("file,3", "file-type")}
                    )
                    recovery = {"properties": [], "files": []}
                    session["observation_identity_misses"] = recovery["properties"]
                    extra["file_recovery"] = recovery["files"]
                receipt, files, _ = await self.capture_session(options, session, **extra)
                if options.recover_missing_backup_reads:
                    receipt["read_recovery"] = recovery
            try:
                if not receipt["source_identity_matches"]:
                    raise ValueError(receipt["source_identity_error"])
                merged, receipt["parameter_merge"] = ParameterApplication(
                    files[3], files[11], files[12]
                ).compile()
                receipt["parameter_transfer_qualification"] = qualify_parameter_additions(
                    merged, receipt["parameter_merge"]
                )
                receipt["instance_edit_supported"] = True
            except ValueError as exc:
                receipt.update(instance_edit_supported=False, compiler_error=str(exc))
            source_digest = receipt.pop("evidence_sha256")
            return evidence({**receipt, "snapshot_evidence_sha256": source_digest})

    def check_capture(self, options):
        receipt, files = self.storage.load(options.capture_id)
        if (
            receipt["target"] != self.target(options)
            or receipt["device"] != options.device
            or receipt["connector_config"] != self.bacnet.config
        ):
            raise ValueError(
                "Select a backup captured from this exact controller route and interface."
            )
        if not receipt.get("source_identity_matches"):
            raise ValueError(
                receipt.get("source_identity_error")
                or "Capture this controller again before reviewing its application."
            )
        return receipt, files

    @staticmethod
    def compile(files, new_instance, new_name=None):
        merged, parameters = ParameterApplication(files[3], files[11], files[12]).compile()
        qualification = qualify_parameter_additions(merged, parameters)
        editor = MoiIdentity(merged)
        q = {
            "source_sha256": editor.source_sha256,
            "expected_instance": editor.instance,
            "new_instance": new_instance,
        }
        if new_name is not None:
            q.update(expected_name=editor.summary()["name"], new_name=new_name)
        edit = editor.preview(**q)
        output, edits = editor.export(**q, plan_sha256=edit["plan_sha256"])
        return output, {
            "parameters": parameters,
            "identity_edit": edits,
            "parameter_transfer_qualification": qualification,
        }

    async def preview(self, **arguments):
        options = NativePreview(**arguments)
        return await self.preview_identity(options)

    async def preview_name_recovery(self, **arguments):
        options = NativeNameRecoveryPreview(**arguments)
        return await self.preview_identity(options)

    async def preview_instance_recovery(self, **arguments):
        options = NativeInstanceRecoveryPreview(**arguments)
        return await self.preview_identity(options)

    async def preview_identity(self, options):
        renaming = options.new_name is not None
        old_instance = ObjectIdentifier(options.device)[1]
        if renaming and options.new_instance != old_instance:
            raise ValueError("A name-only review must preserve the current instance.")
        if not renaming and old_instance == options.new_instance:
            raise ValueError("Choose a different reserved Device instance.")
        async with self.operation(options.operation_id, "review"):
            self.available(options)
            captured, files = self.check_capture(options)
            if renaming and options.new_name == captured["identity"]["object-name"]:
                raise ValueError("Choose a different controller name.")
            output, compilation = self.compile(files, options.new_instance, options.new_name)
            recovery = self.identity_recovery_origin(options, compilation, files)
            config, app = copy.deepcopy(self.bacnet.config), self.bacnet.require()
            if options.new_instance == config["instance"]:
                raise ValueError("The proposed instance belongs to this engineering client.")
            collision = self.name_scope() if renaming else await self.instances._collision(options)
            async with self.path._path(options) as session:
                PropertyEvidence.pin(session, options.router)
                actual, _ = await self.identity(session, options.device)
            if actual != captured["identity"]:
                raise ValueError("Controller identity changed after backup; capture again.")
            body = {
                "profile": PROFILE,
                "target": self.target(options),
                "identity": actual,
                "old_instance": ObjectIdentifier(options.device)[1],
                "new_instance": options.new_instance,
                "change_kind": "name" if renaming else "instance",
                "old_name": actual["object-name"],
                "new_name": options.new_name if renaming else actual["object-name"],
                "capture_id": options.capture_id,
                "snapshot_sha256": captured["evidence_sha256"],
                "application_sha256": sha(files[3]),
                "static_parameters_sha256": sha(files[11]),
                "compilation": compilation,
                "payload_sha256": sha(output),
                "collision_check": collision,
                "parameter_policy": "Immediately before transfer, capture and merge fresh saved parameters. The application and parameter directory must still match this review.",
                "backup_effects": backup_effects(),
                "scope": SCOPE,
                "vendor_runtime_required": False,
                "can_apply": not collision["devices"],
                "connector_config": config,
                "created_at": utc(),
                "expires_at": (datetime.now(UTC) + timedelta(seconds=PLAN_SECONDS)).isoformat(),
                **recovery,
            }
            return self.retain_plan(body, options, app, config)

    def identity_recovery_origin(self, options, compilation, files):
        if not isinstance(options, NativeInstanceRecoveryPreview):
            return self.name_recovery_origin(options, compilation)
        prepared = self.instance_recovery.prepare(
            {
                "receipt_id": options.recovery_parent_receipt,
                "capture_id": options.capture_id,
                "snapshot_sha256": options.snapshot_sha256,
            }
        )
        proposal = prepared["proposal"]
        selected = compilation["identity_edit"]
        if (
            proposal is None
            or prepared["origin_sha256"] != options.recovery_origin_sha256
            or any(
                proposal[key] != getattr(options, key)
                for key in (
                    "capture_id",
                    "snapshot_sha256",
                    "new_instance",
                    "recovery_parent_receipt",
                )
            )
            or selected.get("change_kind") is not None
            or selected.get("old_instance") != prepared["current_instance"]
            or selected.get("new_instance") != prepared["previous_instance"]
            or selected.get("name") != prepared["unchanged_name"]
            or selected.get("root_ref") != prepared["origin"]["root_ref"]
            or selected.get("root_class") != prepared["origin"]["root_class"]
        ):
            raise ValueError("The previous-instance proposal changed; prepare and review it again.")
        _, expected, _ = self.instance_recovery.qualified_inverse(files, options.new_instance)
        if seal(compilation) != seal(expected):
            raise ValueError(
                "The fresh instance compilation differs from its qualified destination."
            )
        return {
            "recovery_origin": prepared["origin"],
            "recovery_origin_sha256": prepared["origin_sha256"],
        }

    def name_recovery_origin(self, options, compilation):
        if not isinstance(options, NativeNameRecoveryPreview):
            return {}
        prepared = self.name_recovery.prepare(
            {
                "receipt_id": options.recovery_parent_receipt,
                "capture_id": options.capture_id,
                "snapshot_sha256": options.snapshot_sha256,
            }
        )
        proposal = prepared["proposal"]
        selected = compilation["identity_edit"]
        if (
            proposal is None
            or prepared["origin_sha256"] != options.recovery_origin_sha256
            or any(
                proposal[key] != getattr(options, key)
                for key in (
                    "capture_id",
                    "snapshot_sha256",
                    "new_instance",
                    "new_name",
                    "recovery_parent_receipt",
                )
            )
            or selected.get("change_kind") != "name"
            or selected.get("old_name") != prepared["current_name"]
            or selected.get("new_name") != prepared["previous_name"]
            or selected.get("old_instance") != selected.get("new_instance")
            or selected.get("old_instance") != prepared["origin"]["instance"]
            or selected.get("root_ref") != prepared["origin"]["root_ref"]
            or selected.get("root_class") != prepared["origin"]["root_class"]
        ):
            raise ValueError("The previous-name proposal changed; prepare and review it again.")
        return {
            "recovery_origin": prepared["origin"],
            "recovery_origin_sha256": prepared["origin_sha256"],
        }

    def retain_plan(self, body, options, app, config, *, lifetime=PLAN_SECONDS):
        token, digest = secrets.token_urlsafe(24), seal(body)
        self.plans = OrderedDict(
            (k, p)
            for k, p in self.plans.items()
            if p["body"]["target"] != body["target"] and p["expires"] > time.monotonic()
        )
        self.plans[token] = {
            "body": body,
            "options": options,
            "app": app,
            "config": config,
            "expires": time.monotonic() + lifetime,
            "digest": digest,
            "credentials_digest": seal(self.credentials.get()),
            "operation_id": options.operation_id,
        }
        while len(self.plans) > 16:
            self.plans.popitem(last=False)
        return {**body, "token": token, "review_sha256": digest}

    async def preview_default(self, **arguments):
        options = DefaultTransferPreview(**arguments)
        return await self.preview_typed_default(options, boolean=False)

    def point_name_source(self, **arguments):
        options = PointNameSource(**arguments)
        if (self.storage.directory / options.capture_id).is_symlink():
            raise ValueError("Native name sources must stay in their original folder.")
        captured, files = self.check_capture(options)
        if captured["evidence_sha256"] != options.snapshot_sha256:
            raise ValueError("The selected native snapshot changed; open it again.")
        return {
            "profile": POINT_NAME_PROFILE,
            "scope": POINT_NAME_SCOPE,
            "capture_id": captured["id"],
            "snapshot_sha256": captured["evidence_sha256"],
            "target": self.target(options),
            "device": options.device,
            "points": PointNameCompiler(files).fields(),
            "controller_queries": False,
            "controller_writes": False,
        }

    async def preview_point_name(self, **arguments):
        options = PointNamePreview(**arguments)
        async with self.operation(options.operation_id, "review-point-name"):
            self.available(options)
            self.point_name_source(**options.model_dump(include=set(PointNameSource.model_fields)))
            captured, files = self.check_capture(options)
            edit = options.model_dump(include=set(PointNameEdit.model_fields))
            output, compilation = compile_point_name(files, edit)
            recovery = self.point_name_recovery_origin(options, compilation)
            if not compilation["selected_edit"]["changed"]:
                raise ValueError("Choose a different point name before transfer.")
            config, app = copy.deepcopy(self.bacnet.config), self.bacnet.require()
            async with self.path._path(options) as session:
                PropertyEvidence.pin(session, options.router)
                actual, _ = await self.identity(session, options.device)
                published = await self.path._read(session, options.object_id, "object-name")
            if (
                actual != captured["identity"]
                or published != compilation["selected_edit"]["before"]
            ):
                raise ValueError("Controller or published point name changed; capture again.")
            body = {
                "profile": PROFILE,
                "operation_profile": POINT_NAME_PROFILE,
                "operation_id": options.operation_id,
                "target": self.target(options),
                "identity": actual,
                "old_instance": ObjectIdentifier(options.device)[1],
                "new_instance": ObjectIdentifier(options.device)[1],
                "change_kind": "point-name",
                "old_name": actual["object-name"],
                "new_name": actual["object-name"],
                "capture_id": options.capture_id,
                "snapshot_sha256": captured["evidence_sha256"],
                "application_sha256": sha(files[3]),
                "static_parameters_sha256": sha(files[11]),
                "point_name_edit": edit,
                "compilation": compilation,
                "payload_sha256": sha(output),
                "collision_check": self.name_scope(),
                "parameter_policy": "Merge fresh saved settings; retain this point reference/name and all other application bytes. Verify the complete application and published point name.",
                "backup_effects": backup_effects(),
                "scope": POINT_NAME_SCOPE,
                "vendor_runtime_required": False,
                "can_apply": True,
                "connector_config": config,
                "created_at": utc(),
                "expires_at": (datetime.now(UTC) + timedelta(seconds=PLAN_SECONDS)).isoformat(),
                **recovery,
            }
            return self.retain_plan(body, options, app, config)

    def point_name_recovery_origin(self, options, compilation):
        if options.recovery_parent_receipt is None:
            return {}
        prepared = self.point_name_recovery.prepare(
            {
                "receipt_id": options.recovery_parent_receipt,
                "capture_id": options.capture_id,
                "snapshot_sha256": options.snapshot_sha256,
            }
        )
        proposal = prepared["proposal"]
        selected = compilation.get("selected_edit", {})
        edit = options.model_dump(include=set(PointNameEdit.model_fields))
        if (
            proposal is None
            or prepared["already_recorded"]
            or prepared["origin_sha256"] != options.recovery_origin_sha256
            or any(proposal.get(k) != v for k, v in edit.items())
            or selected.get("before") != prepared["current_name"]
            or selected.get("after") != prepared["previous_name"]
            or selected.get("character_encoding") != prepared["origin"]["character_encoding"]
        ):
            raise ValueError("Previous point-name proposal changed; prepare and review it again.")
        return {
            "recovery_origin": prepared["origin"],
            "recovery_origin_sha256": prepared["origin_sha256"],
        }

    async def preview_boolean_default(self, **arguments):
        options = BooleanTransferPreview(**arguments)
        return await self.preview_typed_default(options, boolean=True)

    async def preview_enum_default(self, **arguments):
        options = EnumTransferPreview(**arguments)
        return await self.preview_typed_default(options, boolean=False, enumerated=True)

    async def preview_default_batch(self, **arguments):
        options = BatchTransferPreview(**arguments)
        async with self.operation(options.operation_id, "review-default-batch"):
            self.available(options)
            if (self.storage.directory / options.capture_id).is_symlink():
                raise ValueError("Batch native sources must stay in their original folder.")
            captured, files = self.check_capture(options)
            if captured["evidence_sha256"] != options.snapshot_sha256:
                raise ValueError("The batch native snapshot changed; reopen and review again.")
            edit = options.model_dump(include=set(BatchPreview.model_fields))
            output, compilation = compile_batch_defaults(files, edit)
            if compilation["changed_count"] == 0:
                raise ValueError("Change at least one selected typed default before transfer.")
            recovery = batch_recovery_origin(self, options, compilation)
            config, app = copy.deepcopy(self.bacnet.config), self.bacnet.require()
            async with self.path._path(options) as session:
                PropertyEvidence.pin(session, options.router)
                actual, _ = await self.identity(session, options.device)
            if actual != captured["identity"]:
                raise ValueError("Controller identity changed after backup; capture again.")
            body = {
                "profile": PROFILE,
                "operation_profile": BATCH_PROFILE,
                "target": self.target(options),
                "identity": actual,
                "old_instance": ObjectIdentifier(options.device)[1],
                "new_instance": ObjectIdentifier(options.device)[1],
                "change_kind": "default-batch",
                "old_name": actual["object-name"],
                "new_name": actual["object-name"],
                "capture_id": options.capture_id,
                "snapshot_sha256": captured["evidence_sha256"],
                "application_sha256": sha(files[3]),
                "static_parameters_sha256": sha(files[11]),
                "batch_edit": edit,
                "batch_guard": compilation["batch_guard"],
                "compilation": compilation,
                "payload_sha256": sha(output),
                "collision_check": self.default_scope(),
                "parameter_policy": (
                    "Capture fresh application/settings before restore. Application, saved "
                    "directory and every selected effective default/type/capacity/state binding "
                    "must match. Merge other fresh saved values; final payload may differ "
                    "from preview. Verify every selected value, full application and saved settings."
                ),
                "backup_effects": backup_effects(),
                "scope": BATCH_SCOPE,
                "vendor_runtime_required": False,
                "can_apply": True,
                "connector_config": config,
                "created_at": utc(),
                "expires_at": (datetime.now(UTC) + timedelta(seconds=PLAN_SECONDS)).isoformat(),
                **recovery,
            }
            return self.retain_plan(body, options, app, config)

    async def preview_default_wire(self, **arguments):
        options = CombinedTransferPreview(**arguments)
        async with self.operation(options.operation_id, "review-default-wire"):
            self.available(options)
            if (self.storage.directory / options.capture_id).is_symlink():
                raise ValueError("Combined native sources must stay in their original folder.")
            captured, files = self.check_capture(options)
            if captured["evidence_sha256"] != options.snapshot_sha256:
                raise ValueError("The combined native snapshot changed; reopen and review again.")
            edit = options.model_dump(include=set(CombinedPreview.model_fields))
            output, compilation = compile_combined(files, edit)
            if not (
                compilation["selected_default"]["changed"]
                or compilation["selected_wire"]["changed"]
            ):
                raise ValueError("Change the selected default or connection before transfer.")
            config, app = copy.deepcopy(self.bacnet.config), self.bacnet.require()
            async with self.path._path(options) as session:
                PropertyEvidence.pin(session, options.router)
                actual, _ = await self.identity(session, options.device)
            if actual != captured["identity"]:
                raise ValueError("Controller identity changed after backup; capture again.")
            body = {
                "profile": PROFILE,
                "operation_profile": COMBINED_PROFILE,
                "target": self.target(options),
                "identity": actual,
                "old_instance": ObjectIdentifier(options.device)[1],
                "new_instance": ObjectIdentifier(options.device)[1],
                "change_kind": "default-wire",
                "old_name": actual["object-name"],
                "new_name": actual["object-name"],
                "capture_id": options.capture_id,
                "snapshot_sha256": captured["evidence_sha256"],
                "application_sha256": sha(files[3]),
                "static_parameters_sha256": sha(files[11]),
                "combined_edit": edit,
                "combined_guard": compilation["combined_guard"],
                "compilation": compilation,
                "payload_sha256": sha(output),
                "collision_check": self.default_wire_scope(),
                "parameter_policy": (
                    "Capture fresh application/settings before restore. Application, saved "
                    "directory, selected Real default and selected connection configuration "
                    "must match. Merge other fresh saved values; final payload may differ "
                    "from preview. Verify both edits, complete application and saved settings."
                ),
                "backup_effects": backup_effects(),
                "scope": COMBINED_SCOPE,
                "vendor_runtime_required": False,
                "can_apply": True,
                "connector_config": config,
                "created_at": utc(),
                "expires_at": (datetime.now(UTC) + timedelta(seconds=PLAN_SECONDS)).isoformat(),
            }
            return self.retain_plan(body, options, app, config)

    async def preview_wire(self, **arguments):
        options = WireTransferPreview(**arguments)
        async with self.operation(options.operation_id, "review-wire"):
            self.available(options)
            if (self.storage.directory / options.capture_id).is_symlink():
                raise ValueError("Native wire sources must stay in their original folder.")
            captured, files = self.check_capture(options)
            if captured["evidence_sha256"] != options.snapshot_sha256:
                raise ValueError("The native snapshot changed; reopen and review again.")
            edit = options.model_dump(include=set(EffectiveWirePreview.model_fields))
            output, compilation = compile_wire(
                files, edit, _compiler=self.wire_recovery.reviewed_compiler(options, files)
            )
            if not compilation["wire_edit"]["changed"]:
                raise ValueError("Choose a different existing native wire source before transfer.")
            recovery = self.wire_recovery_origin(options, compilation)
            config, app = copy.deepcopy(self.bacnet.config), self.bacnet.require()
            async with self.path._path(options) as session:
                PropertyEvidence.pin(session, options.router)
                actual, _ = await self.identity(session, options.device)
            if actual != captured["identity"]:
                raise ValueError("Controller identity changed after backup; capture again.")
            body = {
                "profile": PROFILE,
                "operation_profile": WIRE_PROFILE,
                "target": self.target(options),
                "identity": actual,
                "old_instance": ObjectIdentifier(options.device)[1],
                "new_instance": ObjectIdentifier(options.device)[1],
                "change_kind": "wire-source",
                "old_name": actual["object-name"],
                "new_name": actual["object-name"],
                "capture_id": options.capture_id,
                "snapshot_sha256": captured["evidence_sha256"],
                "application_sha256": sha(files[3]),
                "static_parameters_sha256": sha(files[11]),
                "wire_edit": edit,
                "wire_guard": compilation["wire_guard"],
                "compilation": compilation,
                "payload_sha256": sha(output),
                "collision_check": self.wire_scope(),
                "parameter_policy": (
                    "Capture fresh application/settings before restore. Application, saved "
                    "directory and selected graph/source/target configuration must match. "
                    "Merge other fresh saved values; the final payload may differ from preview. "
                    "Verify the full native application, effective wire and saved settings."
                ),
                "backup_effects": backup_effects(),
                "scope": WIRE_SCOPE,
                "vendor_runtime_required": False,
                "can_apply": True,
                "connector_config": config,
                "created_at": utc(),
                "expires_at": (datetime.now(UTC) + timedelta(seconds=PLAN_SECONDS)).isoformat(),
                **recovery,
            }
            return self.retain_plan(body, options, app, config)

    async def preview_typed_default(self, options, *, boolean, enumerated=False):
        if boolean and enumerated:
            raise ValueError("Choose one native default datatype.")
        compiler = (
            compile_enum_default
            if enumerated
            else compile_boolean_default
            if boolean
            else compile_default
        )
        profile = (
            ENUM_DEFAULT_PROFILE
            if enumerated
            else BOOLEAN_DEFAULT_PROFILE
            if boolean
            else DEFAULT_PROFILE
        )
        scope = (
            ENUM_DEFAULT_SCOPE
            if enumerated
            else BOOLEAN_DEFAULT_SCOPE
            if boolean
            else DEFAULT_SCOPE
        )
        async with self.operation(options.operation_id, "review-default"):
            self.available(options)
            if (self.storage.directory / options.capture_id).is_symlink():
                raise ValueError("Native default sources must stay in their original folder.")
            captured, files = self.check_capture(options)
            if captured["evidence_sha256"] != options.snapshot_sha256:
                raise ValueError("The native snapshot changed; reopen and review again.")
            if (boolean or enumerated) and options.source_sha256 != sha(files[3]):
                datatype = "Enum" if enumerated else "Boolean"
                raise ValueError(f"The native {datatype} archive changed; reopen and review again.")
            edit = options.model_dump(
                include={
                    "record_ref",
                    "encoded_sha256",
                    "value" if boolean or enumerated else "value_text",
                }
            )
            output, compilation = compiler(files, edit)
            if not compilation["selected_edit"]["changed"]:
                raise ValueError("Choose a different effective native default before transfer.")
            recovery = self.recovery_origin(
                options, compilation, boolean=boolean, enumerated=enumerated
            )
            config, app = copy.deepcopy(self.bacnet.config), self.bacnet.require()
            async with self.path._path(options) as session:
                PropertyEvidence.pin(session, options.router)
                actual, _ = await self.identity(session, options.device)
            if actual != captured["identity"]:
                raise ValueError("Controller identity changed after backup; capture again.")
            body = {
                "profile": PROFILE,
                "operation_profile": profile,
                "target": self.target(options),
                "identity": actual,
                "old_instance": ObjectIdentifier(options.device)[1],
                "new_instance": ObjectIdentifier(options.device)[1],
                "change_kind": "enum-default"
                if enumerated
                else "boolean-default"
                if boolean
                else "signal-default",
                "old_name": actual["object-name"],
                "new_name": actual["object-name"],
                "capture_id": options.capture_id,
                "snapshot_sha256": captured["evidence_sha256"],
                "application_sha256": sha(files[3]),
                "static_parameters_sha256": sha(files[11]),
                "default_edit": edit,
                "compilation": compilation,
                "payload_sha256": sha(output),
                "collision_check": self.default_scope(),
                "parameter_policy": (
                    "Capture fresh application/settings before restore. Application and saved "
                    "directory must match; the selected effective prior value must still match. "
                    "Merge other fresh saved values, so the final payload may differ from the "
                    "preview. Verify both full native application and effective settings."
                ),
                "backup_effects": backup_effects(),
                "scope": scope,
                **({"enum_semantics_verified": False} if enumerated else {}),
                "vendor_runtime_required": False,
                "can_apply": True,
                "connector_config": config,
                "created_at": utc(),
                "expires_at": (datetime.now(UTC) + timedelta(seconds=PLAN_SECONDS)).isoformat(),
                **recovery,
            }
            return self.retain_plan(body, options, app, config)

    def recovery_origin(self, options, compilation, *, boolean=False, enumerated=False):
        """Reconstruct local lineage; a caller-supplied parent is never write authority."""
        if options.recovery_parent_receipt is None:
            return {}
        service = (
            self.enum_recovery
            if enumerated
            else self.boolean_recovery
            if boolean
            else self.default_recovery
        )
        prepared = service.prepare(
            {
                "receipt_id": options.recovery_parent_receipt,
                "capture_id": options.capture_id,
                "snapshot_sha256": options.snapshot_sha256,
            }
        )
        proposal = prepared["proposal"]
        selected = compilation["selected_edit"]
        matches_value = (
            type(selected.get("after_value")) is int
            and selected["after_value"] == prepared["origin"]["previous_effective_value"]
            and compilation["states_text_encoded_sha256"]
            == prepared["origin"]["states_text_encoded_sha256"]
            if enumerated
            else type(selected.get("after_value")) is bool
            and selected["after_value"] is prepared["origin"]["previous_effective_value"]
            if boolean
            else selected["after_bits"] == prepared["origin"]["previous_effective_bits"]
        )
        if (
            proposal is None
            or prepared["origin_sha256"] != options.recovery_origin_sha256
            or proposal["record_ref"] != options.record_ref
            or proposal["encoded_sha256"] != options.encoded_sha256
            or not matches_value
        ):
            raise ValueError("The previous-value proposal changed; prepare and review it again.")
        return {
            "recovery_origin": prepared["origin"],
            "recovery_origin_sha256": prepared["origin_sha256"],
        }

    def wire_recovery_origin(self, options, compilation):
        """Recheck an exact local wire proposal; a parent receipt is not write authority."""
        if options.recovery_parent_receipt is None:
            return {}
        prepared = self.wire_recovery.prepare(
            {
                "receipt_id": options.recovery_parent_receipt,
                "capture_id": options.capture_id,
                "snapshot_sha256": options.snapshot_sha256,
            }
        )
        proposal = prepared["proposal"]
        if (
            proposal is None
            or prepared["origin_sha256"] != options.recovery_origin_sha256
            or seal({key: proposal[key] for key in EffectiveWirePreview.model_fields})
            != seal(options.model_dump(include=set(EffectiveWirePreview.model_fields)))
            or seal(compilation["wire_edit"]["new"]) != seal(prepared["origin"]["previous_tuple"])
            or compilation["wire_edit"]["source_ref"] != prepared["origin"]["previous_source_ref"]
        ):
            raise ValueError("The previous wire proposal changed; prepare and review it again.")
        return {
            "recovery_origin": prepared["origin"],
            "recovery_origin_sha256": prepared["origin_sha256"],
        }

    @staticmethod
    def default_scope():
        return {
            "scope": "One default edit at the selected physical station",
            "devices": [],
            "checked_at": utc(),
            "limitation": "Device instance and name are unchanged; no number is allocated.",
        }

    @staticmethod
    def default_wire_scope():
        return {
            "scope": "One existing Real default and connection at the selected physical station",
            "devices": [],
            "allocation_required": False,
        }

    @staticmethod
    def wire_scope():
        return {
            "scope": "One existing wire-source edit at the selected physical station",
            "devices": [],
            "checked_at": utc(),
            "limitation": "Device and native object identities are retained; no number is allocated.",
        }

    @staticmethod
    def name_scope():
        return {
            "scope": "Name-only edit at the selected physical station",
            "devices": [],
            "checked_at": utc(),
            "limitation": "The existing instance is retained; no new number is allocated.",
        }

    async def observe_name(self, session, intent):
        try:
            actual = await self.instances._identity(session, intent["identity"]["device"])
            expected = {**intent["identity"], "object-name": intent["new_name"]}
            state = (
                "verified_new"
                if actual == expected
                else "verified_old"
                if actual == intent["identity"]
                else "identity_mismatch"
            )
            return {"status": state, "identity": actual, "errors": []}
        except (ValueError, TimeoutError, OSError) as exc:
            return {
                "status": "unconfirmed",
                "identity": None,
                "errors": [(str(exc) or "Identity read timed out.")[:256]],
            }

    async def restore_readiness_probe(self, session, intent):
        observation = (
            await self.observe_name(session, intent)
            if intent.get("change_kind") == "name"
            else await self.instances._observe(session, intent)
        )
        attempt = {
            "observed_at": utc(),
            "identity_status": observation["status"],
            "errors": observation.get("errors", []),
        }
        identity = observation.get("identity")
        if observation["status"] == "verified_new" and identity is not None:
            try:
                attempt["system_status"] = int(
                    await self.path._read(session, identity["device"], "system-status")
                )
            except (ValueError, TimeoutError, OSError) as exc:
                attempt["errors"] = [
                    *attempt["errors"],
                    (str(exc) or "Controller status read timed out.")[:256],
                ]
        return observation, attempt

    async def wait_for_restore_readiness(self, session, intent):
        """Wait for the reviewed station using reads, before entering backup mode."""
        self.phase("waiting for controller after application restore")
        deadline = time.monotonic() + RESTORE_READINESS_SECONDS
        attempts = []
        while True:
            self.path._guard(session)
            try:
                observation, attempt = await asyncio.wait_for(
                    self.restore_readiness_probe(session, intent),
                    timeout=max(0.001, deadline - time.monotonic()),
                )
            except TimeoutError:
                observation = {"status": "unconfirmed", "errors": ["Readiness deadline reached."]}
                attempt = {
                    "observed_at": utc(),
                    "identity_status": observation["status"],
                    "errors": observation["errors"],
                }
            attempts.append(attempt)
            self.storage.event(intent["id"], "restore-readiness-read", attempt)
            ready = attempt.get("system_status") == 0
            # A different identity is evidence to stop, rather than to wait out.
            mismatch = observation["status"] in ("identity_mismatch", "different_instance")
            if ready or mismatch or time.monotonic() >= deadline:
                return {
                    "ready": ready,
                    "read_only": True,
                    "observation": observation,
                    "attempts": attempts,
                }
            await asyncio.sleep(
                max(0, min(RESTORE_READINESS_INTERVAL, deadline - time.monotonic()))
            )

    async def verify(
        self, session, intent, *, recover_missing_file_reply=False, max_extra_file_reads=1
    ):
        self.phase("reading back the physical station")
        change_kind = intent.get("change_kind", "instance")
        if change_kind not in (
            "instance",
            "name",
            "signal-default",
            "boolean-default",
            "enum-default",
            "wire-source",
            "default-wire",
            "default-batch",
            "connection",
            "execution-order",
            "point-name",
            "input",
            "application-restore",
            *INLINE_OPERATIONS,
            "inline-heat",
        ):
            raise ValueError("Unrecognized native transfer operation; retain its evidence.")
        boolean_edit = change_kind == "boolean-default"
        enum_edit = change_kind == "enum-default"
        default_edit = change_kind in ("signal-default", "boolean-default", "enum-default")
        wire_edit = change_kind == "wire-source"
        combined_edit = change_kind == "default-wire"
        batch_edit = change_kind == "default-batch"
        order_edit = change_kind == "execution-order"
        connection_edit = change_kind == "connection"
        point_name_edit = change_kind == "point-name"
        input_edit = change_kind == "input"
        inline_operation = INLINE_OPERATIONS.get(change_kind)
        snapshot_restore = change_kind == "application-restore"
        inline_edit = change_kind == "inline-heat"
        if inline_edit and intent.get("operation_profile") != inline_heat.PROFILE:
            raise ValueError("Unsupported inline reheat commissioning receipt.")
        program_edit = (
            inline_edit
            or snapshot_restore
            or inline_operation is not None
            or default_edit
            or wire_edit
            or point_name_edit
            or input_edit
            or order_edit
            or connection_edit
            or combined_edit
            or batch_edit
        )
        if batch_edit:
            if intent.get("operation_profile") != BATCH_PROFILE:
                raise ValueError("Unsupported native batch transfer evidence; retain it.")
            validate_batch_evidence(intent.get("batch_edit"), intent.get("batch_guard"))
        if combined_edit:
            if intent.get("operation_profile") != COMBINED_PROFILE:
                raise ValueError("Unsupported combined native transfer evidence; retain it.")
            validate_combined_evidence(intent.get("combined_edit"), intent.get("combined_guard"))
        if order_edit:
            if intent.get("operation_profile") != ORDER_PROFILE:
                raise ValueError("Unsupported native order evidence version; retain it.")
            validate_order_evidence(intent.get("order_edit"), intent.get("order_guard"))
            validate_order_lineage(intent)
        inline_image = inline_operation.reconstruct(self, intent) if inline_operation else None
        if snapshot_restore:
            reconstruct_snapshot_restore_intent(self.storage, intent)
        if connection_edit:
            if intent.get("operation_profile") != CONNECTION_PROFILE:
                raise ValueError("Unsupported native connection evidence version; retain it.")
            validate_connection_evidence(
                intent.get("connection_edit"), intent.get("connection_guard")
            )
        if input_edit and intent.get("operation_profile") != input_operation_profile(
            intent.get("input_edit")
        ):
            raise ValueError("Unsupported native input evidence version; retain it.")
        if (
            input_edit
            and intent.get("operation_profile") == TERMINAL_PROFILE
            and intent.get("compilation", {}).get("profile") != TERMINAL_PROFILE
        ):
            raise ValueError("Terminal transfer evidence requires its exact compiler profile.")
        if input_edit:
            from .native_binary_terminal import validate_evidence

            validate_evidence(intent)
            from .native_encoded_terminal_input import validate_evidence as validate_encoded_analog

            validate_encoded_analog(intent)
        if point_name_edit and intent.get("operation_profile") != POINT_NAME_PROFILE:
            raise ValueError("Unsupported native point-name evidence version; retain it.")
        expected_profile = (
            ENUM_DEFAULT_PROFILE
            if enum_edit
            else BOOLEAN_DEFAULT_PROFILE
            if boolean_edit
            else DEFAULT_PROFILE
        )
        if default_edit and intent.get("operation_profile") != expected_profile:
            raise ValueError("Unsupported native default transfer evidence version; retain it.")
        if wire_edit and intent.get("operation_profile") != WIRE_PROFILE:
            raise ValueError("Unsupported native wire transfer evidence version; retain it.")
        if wire_edit:
            validate_wire_evidence(intent.get("wire_edit"), intent.get("wire_guard"))
        renaming = intent.get("change_kind") == "name"
        observed = (
            await self.observe_name(session, intent)
            if renaming
            else await self.instances._observe(session, intent)
        )
        result = {
            "status": "unknown",
            "readback": observed,
            "read_only": False,
            "backup_effects": backup_effects(),
            "observed_at": utc(),
        }
        identity = observed.get("identity")
        if program_edit and identity is not None and identity != intent["identity"]:
            result["error"] = "Controller identity changed during the native application transfer."
            if inline_operation is not None:
                from .native_application_start_failure import inspect_failed_start

                failure = await inspect_failed_start(self, session, intent, identity, inline_image)
                if failure is not None:
                    result["application_start"] = failure
                    result["read_only"] = True
                    result["backup_effects"] = {
                        **backup_effects(),
                        "scope": "acknowledged image readback after a failed application start",
                        "possible_state_commands": [],
                        "file_reads": [3],
                    }
                    if failure["status"] == "image_present_application_not_running":
                        result["error"] = (
                            "The controller retains the acknowledged image and reports no running "
                            "application. Its original recovery image is available."
                        )
            return result
        if identity is not None:
            try:
                status = int(await self.path._read(session, identity["device"], "system-status"))
                result.update(system_status=status, operational=status == 0)
            except (ValueError, TimeoutError, OSError) as exc:
                result["error"] = (
                    "Controller operational status could not be read: " + str(exc)[:256]
                )
                return result
        if observed["status"] not in ("verified_new", "verified_old"):
            return result
        if not result.get("operational"):
            result["error"] = "The new identity responds, but the controller is not operational."
            if inline_operation is not None and result.get("system_status") == 2:
                from .native_application_start_failure import inspect_failed_start, retained_fx

                if retained_fx(intent, identity):
                    proof = await inspect_failed_start(
                        self, session, intent, identity, inline_image
                    )
                    if proof is not None:
                        result.update(
                            application_start=proof,
                            read_only=True,
                            backup_effects={
                                **backup_effects(),
                                "scope": "FX disabled application image comparison",
                                "possible_state_commands": [],
                                "file_reads": [3],
                            },
                        )
            return result
        options = DeviceDetailsRequest(**intent["target"], device=identity["device"])
        try:
            extra = {}
            if recover_missing_file_reply:
                result["file_read_recovery"] = {
                    "maximum_extra_reads": max_extra_file_reads,
                    "attempts": [],
                }
                extra["file_recovery"] = result["file_read_recovery"]["attempts"]
                if max_extra_file_reads > 1:
                    extra["file_recovery_limit"] = max_extra_file_reads
            backup, files, _ = await self.capture_session(
                options, session, identity=observed["identity"], **extra
            )
            if backup.get("closing_identity_misses"):
                result["closing_identity_misses"] = backup["closing_identity_misses"]
            digest = sha(MoiIdentity(files[3]).data)
            result.update(
                verification_capture_id=backup["id"],
                native_sha256=digest,
                expected_native_sha256=intent["native_payload_sha256"],
            )
            _, original_files = self.storage.load(intent["backup_id"])
            if identity == intent["identity"] and digest != intent["native_payload_sha256"]:
                original, _ = ParameterApplication(
                    original_files[3], original_files[11], original_files[12]
                ).compile()
                original_digest = sha(MoiIdentity(original).data)
                if digest == original_digest and backup.get("source_identity_matches"):
                    original_preservation = verify_preservation(
                        original_files,
                        files,
                        old_instance=intent["old_instance"],
                        new_instance=intent["old_instance"],
                    )
                    if snapshot_restore or inline_operation:
                        qualify_restore_counters(
                            files, original_preservation["runtime_counter_changes"]
                        )
                    result["preservation"] = original_preservation
                    if point_name_edit:
                        edit = PointNameEdit(**intent["point_name_edit"])
                        name = await self.path._read(session, edit.object_id, "object-name")
                        if name != intent["compilation"]["selected_edit"]["before"]:
                            raise ValueError("The original published point name is not recovered.")
                        result["published_point_name"] = name
                    if input_edit:
                        result["published_input"] = await self.verify_published_input(
                            session, files, intent["input_edit"]
                        )
                    result["runtime_calibration"] = await read_runtime_calibration(
                        files[3], self.files.exchange, session
                    )
                    status = int(await self.path._read(session, options.device, "system-status"))
                    result.update(
                        system_status=status,
                        operational=status == 0,
                        expected_native_sha256=original_digest,
                        proposed_change_verified=False,
                        recovery={
                            "profile": "native-original-application-readback/1",
                            "original_backup_id": intent["backup_id"],
                            "original_reviewed_native_sha256": intent["native_payload_sha256"],
                            "scope": "Original identity, complete application and saved application settings recovered. The proposed change is not verified. Readback did not restore or replay an application.",
                        },
                    )
                    if status == 0:
                        result["status"] = "recovered_original"
                        self.instances._forget_old_address(session)
                    else:
                        result["error"] = (
                            "Original application matches, but the controller is not operational."
                        )
                    return result
            if observed["status"] != "verified_new":
                result["error"] = (
                    "Original identity responds, but its complete application/settings recovery is not verified."
                )
                return result
            if digest == intent["native_payload_sha256"]:
                name_policy = (
                    {"old_name": intent["old_name"], "new_name": intent["new_name"]}
                    if renaming
                    else {}
                )
                result["preservation"] = (
                    inline_operation.verify(self, intent, files)
                    if inline_operation
                    else inline_heat.verify_inline(original_files, files, intent["inline_edit"])
                    if inline_edit
                    else verify_snapshot_restore(self.storage, intent, files)
                    if snapshot_restore
                    else verify_batch_preservation(
                        original_files, files, intent["batch_edit"], intent["batch_guard"]
                    )
                    if batch_edit
                    else verify_combined_preservation(
                        original_files, files, intent["combined_edit"], intent["combined_guard"]
                    )
                    if combined_edit
                    else verify_input_preservation(
                        original_files,
                        files,
                        intent["input_edit"],
                        allocation_origin=intent.get("allocation_origin"),
                    )
                    if input_edit
                    else verify_point_name_preservation(
                        original_files, files, intent["point_name_edit"]
                    )
                    if point_name_edit
                    else verify_order_preservation(
                        original_files, files, intent["order_edit"], intent["order_guard"]
                    )
                    if order_edit
                    else verify_connection_preservation(
                        original_files,
                        files,
                        intent["connection_edit"],
                        intent["connection_guard"],
                    )
                    if connection_edit
                    else verify_wire_preservation(
                        original_files,
                        files,
                        intent["wire_edit"],
                        intent["wire_guard"],
                        _compiler=self.wire_recovery.recorded_compiler(intent, original_files),
                    )
                    if wire_edit
                    else (
                        (
                            verify_enum_preservation
                            if enum_edit
                            else verify_boolean_preservation
                            if boolean_edit
                            else verify_default_preservation
                        )(original_files, files, intent["default_edit"])
                        if default_edit
                        else verify_preservation(
                            original_files,
                            files,
                            old_instance=intent["old_instance"],
                            new_instance=intent["new_instance"],
                            **name_policy,
                        )
                    )
                )
                if inline_edit:
                    result["inline_operating_state"] = await inline_heat.installed_state(
                        self, session, intent, files
                    )
                if point_name_edit:
                    edit = PointNameEdit(**intent["point_name_edit"])
                    name = await self.path._read(session, edit.object_id, "object-name")
                    result["published_point_name"] = name
                    if name != edit.new_name:
                        result["error"] = "The published point name differs from the reviewed name."
                        return result
                if input_edit:
                    result["published_input"] = await self.verify_published_input(
                        session, files, intent["input_edit"]
                    )
                result["runtime_calibration"] = await read_runtime_calibration(
                    files[3], self.files.exchange, session
                )
                if (
                    snapshot_restore
                    or inline_operation in (inline_monitor, inline_grouped, grouped_valve)
                ) and ("fan_history" in intent["compilation"]):
                    result["fan_history_readback"] = await fan_history.confirm(
                        self, session, intent["compilation"]["fan_history"]
                    )
                if (
                    inline_operation is inline_monitor
                    and intent["compilation"].get("root_layout_version") == 2
                ):
                    result["diagnostic_execution"] = await inline_monitor.observe_execution(
                        self, session, intent
                    )
                status = int(await self.path._read(session, options.device, "system-status"))
                result.update(system_status=status, operational=status == 0)
                if status == 0:
                    result["status"] = "verified"
                    if inline_operation or snapshot_restore:
                        # A reconciliation bypasses finish(). Later sampling
                        # checks must still bind it to this exact transfer.
                        result.update(
                            receipt_id=intent["id"], intent_sha256=intent["evidence_sha256"]
                        )
                    if not program_edit:
                        self.instances._forget_old_address(session)
                else:
                    result["error"] = (
                        "Application bytes match, but the controller is not operational."
                    )
            else:
                result["error"] = (
                    "Device identity changed, but application bytes do not match the transmitted application."
                )
        except SavedCounterMismatch as exc:
            result["error"] = str(exc)
            missed = []
            if (
                inline_operation in (inline_monitor, grouped_valve)
                and identity == intent["identity"]
                and result.get("operational")
                and backup.get("source_identity_matches")
                and digest != intent["native_payload_sha256"]
                and digest == original_digest
            ):
                # The original path already compared the whole merged image
                # and configuration. Its saved counter still fails the guard.
                result["returned_image"] = {
                    "native_sha256": original_digest,
                    "capture_id": intent["backup_id"],
                    "saved_counter_verified": False,
                    "proposed_change_verified": False,
                }
                details = await inspect_elapsed(
                    self,
                    session,
                    {**intent, "native_payload_sha256": digest},
                    files,
                    exc.change,
                    missed=missed,
                )
                if details is not None:
                    result["counter_readback"] = details
            if (
                identity == intent["identity"]
                and result.get("native_sha256") == intent["native_payload_sha256"]
                and result.get("operational")
                and backup.get("source_identity_matches")
            ):
                check = await inspect_elapsed(
                    self, session, intent, files, exc.change, missed=missed
                )
                if check is not None:
                    result["counter_readback"] = check
                    if (
                        check["status"] == "live_matches_application"
                        and inline_operation is inline_monitor
                        and intent["compilation"].get("root_layout_version") == 2
                    ):
                        result["diagnostic_execution"] = await inline_monitor.observe_execution(
                            self, session, intent
                        )
            if missed:
                result["elapsed_read_recovery"] = {"maximum_extra_reads": 2, "attempts": missed}
        except (ValueError, TimeoutError, OSError) as exc:
            result["error"] = (str(exc) or "Application readback timed out.")[:512]
        return result

    async def apply(self, **arguments):
        request = NativeApply(**arguments)
        return await self.apply_reviewed(request, default_edit=False)

    async def apply_default(self, **arguments):
        request = DefaultTransferApply(**arguments)
        return await self.apply_reviewed(request, default_edit=True)

    async def apply_boolean_default(self, **arguments):
        request = DefaultTransferApply(**arguments)
        return await self.apply_reviewed(request, default_edit=True, boolean_edit=True)

    async def apply_enum_default(self, **arguments):
        request = DefaultTransferApply(**arguments)
        return await self.apply_reviewed(request, default_edit=True, enum_edit=True)

    async def apply_wire(self, **arguments):
        request = WireTransferApply(**arguments)
        return await self.apply_reviewed(request, default_edit=False, wire_edit=True)

    async def apply_default_batch(self, **arguments):
        request = BatchTransferApply(**arguments)
        return await self.apply_reviewed(request, default_edit=False, batch_edit=True)

    async def apply_default_wire(self, **arguments):
        request = CombinedTransferApply(**arguments)
        return await self.apply_reviewed(request, default_edit=False, combined_edit=True)

    async def apply_point_name(self, **arguments):
        request = PointNameApply(**arguments)
        return await self.apply_reviewed(request, default_edit=False, point_name_edit=True)

    async def apply_input(self, **arguments):
        return await self.apply_reviewed(
            InputApply(**arguments), default_edit=False, input_edit=True
        )

    async def check_application_capacity(self, session, output) -> int:
        capacity_request = ReadPropertyRequest(objectIdentifier=(10, 3), propertyIdentifier=3380)
        capacity_reply = await self.files.exchange(session, capacity_request, ReadPropertyACK)
        if (
            capacity_reply.objectIdentifier != capacity_request.objectIdentifier
            or capacity_reply.propertyIdentifier != capacity_request.propertyIdentifier
            or capacity_reply.propertyArrayIndex is not None
        ):
            raise ValueError("Application capacity reply does not match its request.")
        capacity = int(capacity_reply.propertyValue.cast_out(Unsigned))
        if capacity <= 0 or len(output) > capacity:
            raise ValueError(
                "Compiled application exceeds the controller-reported application capacity."
            )
        return capacity

    async def dispatch_reviewed_image(
        self,
        session,
        receipt_id,
        output,
        chunk,
        before,
        *,
        prefix="",
        paced=False,
        prefix_probe=None,
        slow_routed=False,
    ):
        """Use the same guarded File 3 transfer for apply and exact-original recovery."""
        self.phase("starting reviewed application restore")
        await self.files.state(
            session,
            "start-restore",
            password=self.credentials.get()["restore"],
            before_send=before("dispatch-start-restore", {}),
        )
        self.storage.event(
            receipt_id, prefix + "ack-start-restore", session["last_application_wire"]
        )
        self.phase("preparing controller application storage")
        self.storage.event(
            receipt_id,
            prefix + "restore-preparation-start",
            {"wait_seconds": RESTORE_PREPARATION_SECONDS},
        )
        await asyncio.sleep(RESTORE_PREPARATION_SECONDS)
        self.path._guard(session)
        self.storage.event(receipt_id, prefix + "restore-preparation-finished", {})
        self.phase("transferring reviewed application")

        def block(detail, packet):
            before("dispatch-application-block", detail)(packet)

        transfer = await self.files.write(
            session,
            3,
            output,
            before_send=block,
            chunk=chunk,
            **({"paced": True} if paced else {}),
            **({"repair_pacing": True} if prefix == "valve-repair-" else {}),
            **({"slow_routed": True} if slow_routed else {}),
            **({"prefix_probe": prefix_probe} if prefix_probe is not None else {}),
        )
        self.storage.event(receipt_id, prefix + "application-file-acknowledged", transfer)
        self.phase("committing reviewed application")
        await self.files.state(
            session, "end-restore", before_send=before("dispatch-end-restore", {})
        )
        self.storage.event(receipt_id, prefix + "ack-end-restore", session["last_application_wire"])
        return transfer

    async def apply_reviewed(
        self,
        request,
        *,
        default_edit,
        boolean_edit=False,
        enum_edit=False,
        wire_edit=False,
        point_name_edit=False,
        input_edit=False,
        order_edit=False,
        connection_edit=False,
        combined_edit=False,
        batch_edit=False,
        snapshot_restore=False,
        inline_kind=None,
        inline_edit=False,
    ):
        if inline_kind is not None and inline_kind not in INLINE_OPERATIONS:
            raise ValueError("Unsupported native inline sequence operation.")
        if inline_kind in (inline_shadow.KIND, inline_activation.KIND):
            # Also retire one-use tokens issued before this image was withdrawn.
            self.plans.pop(request.token, None)
            raise ValueError(inline_shadow.TRANSFER_HOLD)
        inline_operation = INLINE_OPERATIONS.get(inline_kind)
        recover_reply = (
            (snapshot_restore and isinstance(request, RestoreApply))
            or (
                inline_kind == inline_monitor.KIND
                and isinstance(request, inline_monitor.MonitorApply)
            )
            or (
                inline_kind == inline_grouped.KIND
                and isinstance(request, inline_grouped.GroupedApply)
            )
            or (inline_kind == grouped_valve.KIND and isinstance(request, grouped_valve.ValveApply))
        ) and request.recover_missing_file_reply
        if (
            sum(
                (
                    bool(default_edit),
                    bool(wire_edit),
                    bool(point_name_edit),
                    bool(input_edit),
                    bool(order_edit),
                    bool(connection_edit),
                    bool(combined_edit),
                    bool(batch_edit),
                    bool(snapshot_restore),
                    bool(inline_operation),
                    bool(inline_edit),
                )
            )
            > 1
            or ((boolean_edit or enum_edit) and not default_edit)
            or (boolean_edit and enum_edit)
        ):
            raise ValueError("Choose one native transfer operation.")
        program_edit = (
            inline_edit
            or snapshot_restore
            or inline_operation is not None
            or default_edit
            or wire_edit
            or point_name_edit
            or input_edit
            or order_edit
            or connection_edit
            or combined_edit
            or batch_edit
        )
        plan = self.plans.pop(request.token, None)
        if not plan or plan["digest"] != request.review_sha256 or not plan["body"]["can_apply"]:
            raise ValueError(
                "Native application review is changed, blocked, expired or already consumed."
            )
        renaming = plan["body"].get("change_kind") == "name"
        kind = plan["body"].get("change_kind", "instance")
        expected_kind = (
            inline_kind
            if inline_operation
            else "inline-heat"
            if inline_edit
            else "application-restore"
            if snapshot_restore
            else "default-batch"
            if batch_edit
            else "default-wire"
            if combined_edit
            else "input"
            if input_edit
            else "point-name"
            if point_name_edit
            else "execution-order"
            if order_edit
            else "connection"
            if connection_edit
            else "wire-source"
            if wire_edit
            else "enum-default"
            if enum_edit
            else "boolean-default"
            if boolean_edit
            else "signal-default"
        )
        if kind not in ((expected_kind,) if program_edit else ("instance", "name")):
            raise ValueError("This review belongs to a different native transfer operation.")
        if inline_operation:
            inline_operation.validate_review(plan)
        if inline_edit:
            inline_heat.validate_review(plan)
        if snapshot_restore:
            if seal(plan["body"]) != plan["digest"]:
                raise ValueError("The exact retained application restore review changed.")
            self.validate_restore_plan(plan["body"], plan["options"])
        if batch_edit:
            if (
                plan["body"].get("operation_profile") != BATCH_PROFILE
                or seal(plan["body"]) != plan["digest"]
                or plan["body"].get("batch_edit")
                != plan["options"].model_dump(include=set(BatchPreview.model_fields))
            ):
                raise ValueError("The exact native batch review changed; review again.")
            validate_batch_evidence(plan["body"].get("batch_edit"), plan["body"].get("batch_guard"))
            validate_batch_recovery_plan(plan["body"], plan["options"])
        if combined_edit and (
            plan["body"].get("operation_profile") != COMBINED_PROFILE
            or seal(plan["body"]) != plan["digest"]
            or plan["body"].get("combined_edit")
            != plan["options"].model_dump(include=set(CombinedPreview.model_fields))
        ):
            raise ValueError("The exact combined native review changed; review again.")
        if combined_edit:
            validate_combined_evidence(
                plan["body"].get("combined_edit"), plan["body"].get("combined_guard")
            )
        if default_edit and plan["body"].get("operation_profile") != (
            ENUM_DEFAULT_PROFILE
            if enum_edit
            else BOOLEAN_DEFAULT_PROFILE
            if boolean_edit
            else DEFAULT_PROFILE
        ):
            raise ValueError("Unsupported native default transfer evidence version; retain it.")
        if wire_edit and plan["body"].get("operation_profile") != WIRE_PROFILE:
            raise ValueError("Unsupported native wire transfer evidence version; retain it.")
        if order_edit:
            if (
                plan["body"].get("operation_profile") != ORDER_PROFILE
                or seal(plan["body"]) != plan["digest"]
                or plan["body"].get("order_edit")
                != plan["options"].model_dump(include=set(OrderPreview.model_fields))
            ):
                raise ValueError("The exact native order review changed; review again.")
            validate_order_evidence(plan["body"].get("order_edit"), plan["body"].get("order_guard"))
            validate_order_recovery_plan(plan["body"], plan["options"])
        if connection_edit and plan["body"].get("operation_profile") != CONNECTION_PROFILE:
            raise ValueError("Unsupported native connection evidence version; retain it.")
        if connection_edit and seal(plan["body"]) != plan["digest"]:
            raise ValueError("The retained native connection review changed; review again.")
        if point_name_edit and plan["body"].get("operation_profile") != POINT_NAME_PROFILE:
            raise ValueError("Unsupported native point-name evidence version; retain it.")
        if input_edit and plan["body"].get("operation_profile") != input_operation_profile(
            plan["body"].get("input_edit")
        ):
            raise ValueError("Unsupported native input evidence version; retain it.")
        if (
            input_edit
            and plan["body"].get("operation_profile") == TERMINAL_PROFILE
            and (
                seal(plan["body"]) != plan["digest"]
                or plan["body"].get("compilation", {}).get("profile") != TERMINAL_PROFILE
                or plan["body"]["input_edit"] != plan["options"].edit.model_dump()
            )
        ):
            raise ValueError("The exact terminal transfer review changed; review again.")
        if input_edit:
            from .native_binary_terminal import PROFILE as BINARY_TERMINAL_PROFILE
            from .native_binary_terminal import validate_evidence

            validate_evidence(plan["body"])
            from .native_encoded_terminal_input import PROFILE as ENCODED_ANALOG_PROFILE
            from .native_encoded_terminal_input import validate_evidence as validate_encoded_analog

            validate_encoded_analog(plan["body"])
            if plan["body"].get("operation_profile") == ENCODED_ANALOG_PROFILE and (
                seal(plan["body"]) != plan["digest"]
                or seal(plan["body"]["input_edit"]) != seal(plan["options"].edit.model_dump())
            ):
                raise ValueError("The exact encoded analog terminal review changed; review again.")
            if plan["body"].get("operation_profile") == BINARY_TERMINAL_PROFILE and (
                seal(plan["body"]) != plan["digest"]
                or seal(plan["body"]["input_edit"]) != seal(plan["options"].edit.model_dump())
            ):
                raise ValueError("The exact binary terminal review changed; review again.")
            validate_terminal_recovery_plan(plan["body"], plan["options"])
            validate_encoded_analog_recovery_plan(plan["body"], plan["options"])
            validate_binary_terminal_recovery_plan(plan["body"], plan["options"])
        read_block = False
        deliver_absent = False
        prefix_progress = False
        first_block = False
        slow_routed = False
        if inline_operation in (inline_grouped, grouped_valve):
            flow_hold.confirm(plan["options"], request.heating_flow_owner_confirmed)
            slow_routed = request.slow_routed_confirmed
            inline_grouped.confirm_spacing(plan["body"], slow_routed)
            if plan["options"].slow_routed_transfer is not slow_routed:
                raise ValueError("The routed transfer spacing changed after review.")
        if inline_operation is grouped_valve:
            read_block = request.block_readback_confirmed
            deliver_absent = request.absent_block_confirmed
            prefix_progress = request.prefix_progress_confirmed
            first_block = request.first_block_confirmed
            valve_prefix.confirm_option(
                plan["body"], read_block, deliver_absent, prefix_progress, first_block
            )
            if plan["options"].verify_first_block is not first_block:
                raise ValueError("Confirm exactly the reviewed first block check.")
            if plan["options"].check_prefix_progress is not prefix_progress:
                raise ValueError("Confirm exactly the reviewed File 3 progress checks.")
            if plan["options"].deliver_absent_block is not deliver_absent:
                raise ValueError("The absent block policy changed after review.")
            if read_block and self.files.block_reply_timeout is None:
                raise ValueError("Configure the application block reply timeout before review.")
        history_required = (
            snapshot_restore or inline_operation in (inline_monitor, inline_grouped, grouped_valve)
        ) and ("fan_history" in plan["body"]["compilation"])
        if getattr(request, "fan_history_confirmed", False) is not history_required:
            raise ValueError("Confirm the exact fan history selection in this review.")
        if (
            inline_operation is inline_grouped
            and request.combined_observation_confirmed is not plan["options"].combined_observation
        ):
            raise ValueError("Confirm only the combined observation selected in this review.")
        if inline_operation is grouped_valve and request.response_change_confirmed is not (
            plan["options"].previous_valve is not None
        ):
            raise ValueError("Confirm only the heating response change selected in this review.")
        if (
            not request.application_transfer_confirmed
            or (
                combined_edit
                and not (request.default_change_confirmed and request.wire_change_confirmed)
            )
            or (batch_edit and not request.defaults_change_confirmed)
            or (snapshot_restore and not request.historical_application_confirmed)
            or (inline_operation and not getattr(request, inline_operation.CONFIRMATION))
            or (inline_edit and not request.inline_heat_confirmed)
            or (wire_edit and not request.wire_change_confirmed)
            or (order_edit and not request.order_change_confirmed)
            or (connection_edit and not request.connection_change_confirmed)
            or (default_edit and not request.default_change_confirmed)
            or (point_name_edit and not request.point_name_confirmed)
            or (
                input_edit
                and not (request.input_change_confirmed and request.physical_wiring_confirmed)
            )
            or (not program_edit and renaming and not request.name_change_confirmed)
            or (not program_edit and not renaming and not request.allocation_confirmed)
        ):
            raise ValueError("Confirm the reviewed change and application transfer.")
        body, options = plan["body"], plan["options"]
        receipt_id, intent, dispatched = secrets.token_hex(16), None, False
        result = {
            "status": "not_sent",
            "may_have_applied": False,
            "protocol_accepted": False,
            "errors": [],
        }
        try:
            async with self.operation(request.operation_id, "apply"):
                self.available(options)
                self.storage.require_capture_capacity(2)
                if (
                    self.bacnet.require() is not plan["app"]
                    or self.bacnet.config != plan["config"]
                    or time.monotonic() >= plan["expires"]
                ):
                    raise ValueError("Interface or review changed; review again.")
                if seal(self.credentials.get()) != plan["credentials_digest"]:
                    raise ValueError("Transfer credentials changed; review again.")
                collision = (
                    inline_operation.scope()
                    if inline_operation
                    else self.name_scope()
                    if inline_edit
                    else self.restore_scope()
                    if snapshot_restore
                    else self.default_scope()
                    if batch_edit
                    else self.default_wire_scope()
                    if combined_edit
                    else self.order_scope()
                    if order_edit
                    else self.connection_scope()
                    if connection_edit
                    else self.wire_scope()
                    if wire_edit
                    else self.default_scope()
                    if default_edit
                    else self.name_scope()
                    if renaming or point_name_edit or input_edit
                    else await self.instances._collision(options)
                )
                if collision["devices"]:
                    raise ValueError(
                        "The proposed number answered the fresh collision query. No transfer was sent."
                    )
                async with self.path._path(options) as session:
                    PropertyEvidence.pin(session, options.router)
                    grouped_reads = inline_operation in (inline_grouped, grouped_valve)
                    preflight_misses = []
                    with preflight.scope(
                        session, "apply identity", preflight_misses, enabled=grouped_reads
                    ):
                        actual, _ = await self.identity(session, options.device)
                    if actual != body["identity"]:
                        raise ValueError("Controller identity changed after review.")
                    if point_name_edit:
                        name = await self.path._read(session, options.object_id, "object-name")
                        if name != body["compilation"]["selected_edit"]["before"]:
                            raise ValueError("The published point name changed after review.")
                    if input_edit:
                        _, reviewed_files = self.storage.load(body["capture_id"])
                        await self.input_live_guard(
                            session, options, body["compilation"], reviewed_files
                        )
                    backup, files, chunk = await self.capture_session(
                        options, session, identity=actual
                    )
                    if (
                        sha(files[3]) != body["application_sha256"]
                        or sha(files[11]) != body["static_parameters_sha256"]
                    ):
                        raise ValueError(
                            "Application or saved parameter directory changed after review. Capture and review again."
                        )
                    output, compilation = (
                        inline_operation.fresh_compile(self, body, files)
                        if inline_operation
                        else inline_heat.compile_fresh(self, body, files)
                        if inline_edit
                        else reconstruct_snapshot_restore(self.storage, body, files)
                        if snapshot_restore
                        else compile_batch_defaults(
                            files,
                            body["batch_edit"],
                            fresh=True,
                            expected_guard=body["batch_guard"],
                        )
                        if batch_edit
                        else compile_combined(
                            files,
                            body["combined_edit"],
                            fresh=True,
                            expected_guard=body["combined_guard"],
                        )
                        if combined_edit
                        else compile_input(
                            files,
                            body["input_edit"],
                            allocation_origin=body.get("allocation_origin"),
                        )
                        if input_edit
                        else compile_point_name(files, body["point_name_edit"])
                        if point_name_edit
                        else compile_order(
                            files,
                            body["order_edit"],
                            fresh=True,
                            expected_guard=body["order_guard"],
                        )
                        if order_edit
                        else compile_connection(
                            files,
                            body["connection_edit"],
                            fresh=True,
                            expected_guard=body["connection_guard"],
                        )
                        if connection_edit
                        else compile_wire(
                            files,
                            body["wire_edit"],
                            fresh=True,
                            expected_guard=body["wire_guard"],
                            _compiler=self.wire_recovery.reviewed_compiler(options, files),
                        )
                        if wire_edit
                        else (
                            (
                                compile_enum_default
                                if enum_edit
                                else compile_boolean_default
                                if boolean_edit
                                else compile_default
                            )(
                                files,
                                body["default_edit"],
                                **(
                                    {
                                        "expected_prior_value": body["compilation"][
                                            "selected_edit"
                                        ]["before_value"]
                                    }
                                    if boolean_edit or enum_edit
                                    else {
                                        "expected_prior_bits": body["compilation"]["selected_edit"][
                                            "before_bits"
                                        ]
                                    }
                                ),
                                **(
                                    {
                                        "expected_states_text_sha256": body["compilation"][
                                            "states_text_encoded_sha256"
                                        ]
                                    }
                                    if enum_edit
                                    else {}
                                ),
                            )
                            if default_edit
                            else self.compile(files, options.new_instance, options.new_name)
                        )
                    )
                    await self.check_application_capacity(session, output)
                    if inline_operation:
                        if grouped_reads:
                            self.phase("checking grouped station and allocation before transfer")
                        with preflight.scope(
                            session,
                            "apply station and allocation",
                            preflight_misses,
                            enabled=grouped_reads,
                        ):
                            if inline_operation in (inline_monitor, inline_grouped) and getattr(
                                options, "paired_allocation_reads", False
                            ):
                                await inline_operation.guard(
                                    self, session, actual, compilation, paired=True
                                )
                            else:
                                await inline_operation.guard(self, session, actual, compilation)
                        if inline_operation in (inline_monitor, inline_grouped, grouped_valve):
                            if grouped_reads:
                                self.phase("checking grouped input priorities before transfer")
                            with preflight.scope(
                                session,
                                "apply network inputs",
                                preflight_misses,
                                enabled=grouped_reads,
                            ):
                                fallback = await inline_operation.guard_network_commands(
                                    self, session, actual, files, compilation["root"], options
                                )
                            if fallback != body["live_review"].get("local_fallback"):
                                raise ValueError("The reviewed local fallback has changed.")
                    if input_edit:
                        await self.input_live_guard(session, options, compilation, files)
                    if inline_edit:
                        await inline_heat.live_review(self, session, options, actual, compilation)
                    if history_required:
                        if sha(output) != body["payload_sha256"] or (
                            compilation.get("fan_history") != body["compilation"]["fan_history"]
                        ):
                            raise ValueError("The paired fan history changed before transfer.")
                        checked = await fan_history.confirm(
                            self, session, compilation["fan_history"]
                        )
                    # A concurrent import can use the space observed before the fresh backup.
                    self.storage.require_capture_capacity()
                    # Durable payload and original backup exist before the first restore request.
                    private_folder = self.storage.directory / backup["id"]
                    private_write(private_folder / "reviewed-application.bin", output)
                    self.available(options)
                    # Submission already consumed a current token before any field checks.
                    # Only a reviewed, output-independent large drawing may explicitly
                    # reserve extra validation time on a slow trunk.
                    dispatch_by = (
                        inline_grouped.dispatch_deadline(plan)
                        if inline_operation is inline_grouped
                        else plan["expires"]
                    )
                    if (
                        self.bacnet.require() is not plan["app"]
                        or self.bacnet.config != plan["config"]
                        or time.monotonic() >= dispatch_by
                        or seal(self.credentials.get()) != plan["credentials_digest"]
                    ):
                        raise ValueError(
                            "Native application review or credentials changed during preflight. Review again."
                        )
                    recovery = (
                        {}
                        if snapshot_restore or inline_edit or inline_operation
                        else batch_recovery_origin(self, options, compilation)
                        if batch_edit
                        else {}
                        if combined_edit
                        else {
                            **terminal_recovery_origin(self, options, compilation),
                            **encoded_analog_recovery_origin(self, options, compilation),
                            **binary_terminal_recovery_origin(self, options, compilation),
                        }
                        if input_edit
                        else order_recovery_origin(self, options, compilation)
                        if order_edit
                        else {}
                        if connection_edit
                        else self.point_name_recovery_origin(options, compilation)
                        if point_name_edit
                        else self.wire_recovery_origin(options, compilation)
                        if wire_edit
                        else self.recovery_origin(
                            options, compilation, boolean=boolean_edit, enumerated=enum_edit
                        )
                        if default_edit
                        else self.identity_recovery_origin(options, compilation, files)
                    )
                    if recovery and any(body.get(key) != value for key, value in recovery.items()):
                        raise ValueError("The recovery origin changed after review. Prepare again.")
                    if snapshot_restore:
                        checked_output, checked_compilation = reconstruct_snapshot_restore(
                            self.storage, body, files
                        )
                        if checked_output != output or checked_compilation != compilation:
                            raise ValueError(
                                "Retained restore sources changed before durable intent."
                            )
                    intent = self.storage.intent(
                        {
                            **{
                                k: body[k]
                                for k in (
                                    "target",
                                    "identity",
                                    "old_instance",
                                    "new_instance",
                                    "change_kind",
                                    "old_name",
                                    "new_name",
                                    "connector_config",
                                )
                            },
                            "id": receipt_id,
                            "operation_id": request.operation_id,
                            "review_sha256": request.review_sha256,
                            "review_capture_id": body["capture_id"],
                            **(
                                {"fan_history_confirmed": True, "fan_history_preflight": checked}
                                if history_required
                                else {}
                            ),
                            "backup_id": backup["id"],
                            "payload_sha256": sha(output),
                            "native_payload_sha256": sha(MoiIdentity(output).data),
                            "compilation": compilation,
                            "collision_check": collision,
                            **(
                                {
                                    "operation_profile": inline_operation.PROFILE,
                                    **(
                                        {"missed_preflight_reads": preflight_misses}
                                        if preflight_misses
                                        else {}
                                    ),
                                    **inline_operation.receipt_fields(options),
                                    inline_operation.CONFIRMATION: True,
                                    **(
                                        {"combined_observation_confirmed": True}
                                        if inline_operation is inline_grouped
                                        and request.combined_observation_confirmed
                                        else {}
                                    ),
                                    **(
                                        {"response_change_confirmed": True}
                                        if inline_operation is grouped_valve
                                        and request.response_change_confirmed
                                        else {}
                                    ),
                                }
                                if inline_operation
                                else {
                                    "operation_profile": inline_heat.PROFILE,
                                    "inline_edit": body["inline_edit"],
                                    "inline_heat_confirmed": True,
                                }
                                if inline_edit
                                else {}
                            ),
                            **(
                                {
                                    "operation_profile": SNAPSHOT_RESTORE_PROFILE,
                                    "restore_source": body["restore_source"],
                                    "review_snapshot_sha256": body["snapshot_sha256"],
                                    "historical_application_confirmed": request.historical_application_confirmed,
                                }
                                if snapshot_restore
                                else {}
                            ),
                            **(
                                {
                                    "batch_edit": body["batch_edit"],
                                    "batch_guard": body["batch_guard"],
                                    "operation_profile": BATCH_PROFILE,
                                    "defaults_change_confirmed": request.defaults_change_confirmed,
                                    "enum_semantics_verified": False,
                                }
                                if batch_edit
                                else {}
                            ),
                            **(
                                {
                                    "combined_edit": body["combined_edit"],
                                    "combined_guard": body["combined_guard"],
                                    "operation_profile": COMBINED_PROFILE,
                                    "default_change_confirmed": request.default_change_confirmed,
                                    "wire_change_confirmed": request.wire_change_confirmed,
                                }
                                if combined_edit
                                else {}
                            ),
                            **(
                                {
                                    "input_edit": body["input_edit"],
                                    "allocation_origin": body.get("allocation_origin"),
                                    "operation_profile": input_operation_profile(
                                        body["input_edit"]
                                    ),
                                    "input_change_confirmed": request.input_change_confirmed,
                                    "physical_wiring_confirmed": request.physical_wiring_confirmed,
                                }
                                if input_edit
                                else {}
                            ),
                            **(
                                {
                                    "point_name_edit": body["point_name_edit"],
                                    "operation_profile": POINT_NAME_PROFILE,
                                    "point_name_confirmed": request.point_name_confirmed,
                                }
                                if point_name_edit
                                else {}
                            ),
                            **(
                                {
                                    "order_edit": body["order_edit"],
                                    "order_guard": body["order_guard"],
                                    "operation_profile": ORDER_PROFILE,
                                    "order_change_confirmed": request.order_change_confirmed,
                                    "review_snapshot_sha256": body["snapshot_sha256"],
                                }
                                if order_edit
                                else {}
                            ),
                            **(
                                {
                                    "connection_edit": body["connection_edit"],
                                    "connection_guard": body["connection_guard"],
                                    "operation_profile": CONNECTION_PROFILE,
                                    "connection_change_confirmed": request.connection_change_confirmed,
                                }
                                if connection_edit
                                else {}
                            ),
                            **(
                                {
                                    "wire_edit": body["wire_edit"],
                                    "wire_guard": body["wire_guard"],
                                    "operation_profile": WIRE_PROFILE,
                                    "wire_change_confirmed": request.wire_change_confirmed,
                                }
                                if wire_edit
                                else {}
                            ),
                            **(
                                {
                                    "default_edit": body["default_edit"],
                                    "operation_profile": ENUM_DEFAULT_PROFILE
                                    if enum_edit
                                    else BOOLEAN_DEFAULT_PROFILE
                                    if boolean_edit
                                    else DEFAULT_PROFILE,
                                    "default_change_confirmed": request.default_change_confirmed,
                                    **(
                                        {"review_snapshot_sha256": body["snapshot_sha256"]}
                                        if enum_edit and recovery
                                        else {}
                                    ),
                                    **({"enum_semantics_verified": False} if enum_edit else {}),
                                }
                                if default_edit
                                else {}
                            ),
                            "allocation_confirmed": getattr(request, "allocation_confirmed", False),
                            "name_change_confirmed": getattr(
                                request, "name_change_confirmed", False
                            ),
                            "application_transfer_confirmed": True,
                            **({"block_readback_confirmed": True} if read_block else {}),
                            **({"absent_block_confirmed": True} if deliver_absent else {}),
                            **({"prefix_progress_confirmed": True} if prefix_progress else {}),
                            **({"first_block_confirmed": True} if first_block else {}),
                            **(
                                {"heating_flow_owner_confirmed": True}
                                if inline_operation in (inline_grouped, grouped_valve)
                                and request.heating_flow_owner_confirmed
                                else {}
                            ),
                            **({"slow_routed_confirmed": True} if slow_routed else {}),
                            **({"recover_missing_file_reply": True} if recover_reply else {}),
                            **recovery,
                        }
                    )

                    def before(stage, detail):
                        def dispatch(packet):
                            nonlocal dispatched
                            PropertyEvidence(self.path).guard(session)
                            self.storage.event(
                                receipt_id,
                                stage,
                                {
                                    **detail,
                                    "invoke_id": packet.apduInvokeID,
                                    "service": packet.apduService,
                                },
                            )
                            dispatched = True

                        return dispatch

                    pace = (
                        inline_operation in (inline_grouped, grouped_valve)
                        and "routed_block_pause_seconds" in intent["compilation"]
                    )
                    extra = (
                        {"prefix_probe": valve_prefix.PrefixProbe(self, intent)}
                        if read_block
                        else {}
                    )
                    transfer = await self.dispatch_reviewed_image(
                        session,
                        receipt_id,
                        output,
                        chunk,
                        before,
                        **({"paced": True} if pace else {}),
                        **({"slow_routed": True} if slow_routed else {}),
                        **extra,
                    )
                    if read_block and "block_readback" in transfer:
                        result.update(
                            block_readback=transfer["block_readback"], all_block_acks_received=False
                        )
                    result.update(protocol_accepted=True, may_have_applied=True)
                    readiness = await self.wait_for_restore_readiness(session, intent)
                    result["restore_readiness"] = readiness
                    if readiness["ready"]:
                        extra = {}
                        if recover_reply:
                            active = self.storage.receipt(receipt_id)
                            if (
                                active["intent"] != intent
                                or not active["pending"]
                                or active["result"] is not None
                                or not _confirmed_restore(active)
                            ):
                                raise ValueError(
                                    "Confirm the transfer receipt before verification."
                                )
                            extra["recover_missing_file_reply"] = True
                        result.update(await self.verify(session, intent, **extra))
                    else:
                        result["readback"] = readiness["observation"]
                        latest = next(
                            (a for a in reversed(readiness["attempts"]) if "system_status" in a),
                            {},
                        )
                        if "system_status" in latest:
                            result.update(system_status=latest["system_status"], operational=False)
                            result["error"] = "The controller is not operational after restore."
                        result["errors"].append(
                            "The reviewed controller did not become ready for verification. "
                            "No transfer was repeated; use the retained receipt for readback."
                        )
        except (ValueError, TimeoutError, OSError, sqlite3.Error, asyncio.CancelledError) as exc:
            result["errors"].append((str(exc) or "Native operation cancelled or timed out.")[:512])
        result["may_have_applied"] = dispatched
        if result["status"] not in ("verified", "recovered_original"):
            result["status"] = "unknown" if dispatched else "not_sent"
        if intent is None:
            return {
                "intent": None,
                "result": {**result, "finished_at": utc()},
                "pending": False,
                "events": [],
            }
        result["intent_sha256"] = intent["evidence_sha256"]
        try:
            return self.storage.finish(receipt_id, result)
        except (ValueError, OSError, sqlite3.Error) as exc:
            result["errors"].append("Final receipt could not be saved: " + str(exc)[:256])
            return {"intent": intent, "result": result, "pending": True, "events": []}

    async def reconcile(self, **arguments):
        request = NativeReadback(**arguments)
        receipt = self.storage.receipt(request.receipt_id)
        intent = receipt["intent"]
        options = DeviceDetailsRequest(**intent["target"], device=intent["identity"]["device"])
        async with self.operation(request.operation_id, "readback"):
            extra = {}
            if request.recover_missing_file_reply:
                active = self.storage.receipt(request.receipt_id)
                outcome = active["result"] or {}
                if (
                    active != receipt
                    or not active["pending"]
                    or outcome.get("receipt_id") != intent["id"]
                    or outcome.get("intent_sha256") != intent["evidence_sha256"]
                ):
                    raise ValueError("Select a pending application with a confirmed transfer.")
                if outcome.get("protocol_accepted") is not True or not _confirmed_restore(active):
                    if (
                        intent["change_kind"] != grouped_valve.KIND
                        or intent["connector_config"] != self.bacnet.config
                    ):
                        raise ValueError("Select a pending application with a confirmed transfer.")
                    # Only the completed return qualifies for extra File reads.
                    # This never retries the unacknowledged application write.
                    from .native_valve_return import journal

                    journal(self, active)
                extra["recover_missing_file_reply"] = True
                if request.max_extra_file_reads > 1:
                    extra["max_extra_file_reads"] = request.max_extra_file_reads
            self.instances._endpoint(options, self.bacnet.require())
            if self.bacnet.config.get("local_address") != intent["connector_config"].get(
                "local_address"
            ):
                raise ValueError("Reconnect the receipt original local interface for readback.")
            self.storage.require_capture_capacity()
            async with self.path._path(options) as session:
                PropertyEvidence.pin(session, options.router)
                result = await self.verify(session, intent, **extra)
            return self.storage.resolve(request.receipt_id, result)


def native_application_router(service):
    from . import native_elapsed_checkpoint as checkpoint
    from . import native_failed_start_return as failed_start
    from . import native_interrupted_restore as interrupted
    from . import native_valve_repair as repair
    from .native_backup_integrity import (
        BackupIntegrityCheck,
        BackupStorageQuery,
        NativeBackupIntegrity,
    )
    from .native_backup_lifecycle import (
        BackupLibraryQuery,
        BackupLifecycleChange,
        NativeBackupLifecycle,
    )
    from .native_monitor_return import ReturnApply, ReturnReview, apply_return, review_return

    router = APIRouter(prefix="/api/bacnet/controller/native-application")

    @router.post("/inline-sequence/failed-start/review")
    async def review_failed_start(body: failed_start.Review):
        return await failed_start.review(service, body)

    @router.post("/inline-sequence/failed-start/apply")
    async def return_failed_start(body: failed_start.Apply):
        return await failed_start.apply(service, body)

    @router.post("/inline-sequence/valve-repair/review")
    async def review_valve_repair(body: repair.Review):
        return await repair.review(service, body)

    @router.post("/inline-sequence/valve-repair/apply")
    async def apply_valve_repair(body: repair.Apply):
        return await repair.apply(service, body)

    @router.post("/restore/interrupted/review")
    async def review_interrupted_restore(body: interrupted.Review):
        return await interrupted.review(service, body)

    @router.post("/restore/interrupted/apply")
    async def apply_interrupted_restore(body: interrupted.Apply):
        return await interrupted.apply(service, body)

    @router.post("/inline-monitor/return/review")
    async def review_monitor_return(body: ReturnReview):
        return await review_return(service, body)

    @router.post("/inline-monitor/return/apply")
    async def apply_monitor_return(body: ReturnApply):
        return await apply_return(service, body)

    @router.post("/installed/elapsed/review")
    async def review_installed_elapsed(body: checkpoint.InstalledReview):
        return await checkpoint.review(service, body)

    @router.post("/installed/elapsed/apply")
    async def apply_installed_elapsed(body: checkpoint.CheckpointApply):
        return await checkpoint.apply(service, body, installed=True)

    @router.post("/inline-monitor/return/elapsed/review")
    async def review_elapsed_checkpoint(body: checkpoint.CheckpointReview):
        return await checkpoint.review(service, body)

    @router.post("/inline-monitor/return/elapsed/apply")
    async def apply_elapsed_checkpoint(body: checkpoint.CheckpointApply):
        return await checkpoint.apply(service, body)

    @router.post("/inline-heat/review")
    async def review_inline_heat(body: inline_heat.InlineReview):
        return await inline_heat.preview(service, body)

    @router.post("/inline-heat/apply")
    async def apply_inline_heat(body: inline_heat.InlineApply):
        return await service.apply_reviewed(body, default_edit=False, inline_edit=True)

    library = NativeBackupLifecycle(service.storage)
    integrity = NativeBackupIntegrity(service.storage)

    @router.post("/backup-library/storage-inventory")
    def inspect_backup_storage(body: BackupStorageQuery):
        return integrity.inventory(body.model_dump())

    @router.post("/backup-library/check-originals")
    def check_backup_originals(body: BackupIntegrityCheck):
        return integrity.check(body.model_dump())

    @router.post("/backup-library/list")
    def list_backups(body: BackupLibraryQuery):
        return library.list(body.model_dump())

    @router.post("/backup-library/change")
    async def change_backup(body: BackupLifecycleChange):
        if service.active:
            raise ValueError("Finish the active native operation before managing retained backups.")
        return library.change(body.model_dump())

    @router.get("/status")
    def status():
        return service.status()

    @router.post("/credentials")
    async def credentials(body: NativeCredentials):
        if service.active:
            raise ValueError("Finish the active native operation before changing credentials.")
        service.plans.clear()
        return service.credentials.set(
            body.backup.get_secret_value(), body.restore.get_secret_value()
        )

    @router.post("/capture")
    async def capture(body: NativeBackupCapture):
        return await service.capture(**body.model_dump())

    @router.post("/preview")
    async def preview(body: NativePreview):
        return await service.preview(**body.model_dump())

    @router.post("/inline-sequence/activate/review")
    async def review_inline_activation(body: inline_activation.ActivationReview):
        return await inline_activation.review(service, body)

    @router.post("/inline-sequence/activate/apply")
    async def apply_inline_activation(body: inline_activation.ActivationApply):
        return await service.apply_reviewed(
            body, default_edit=False, inline_kind=inline_activation.KIND
        )

    @router.post("/inline-sequence/draft/review")
    def review_local_inline_program(body: inline_draft.RetainedDraft):
        return inline_draft.from_captures(service, body)[1]

    @router.post("/inline-sequence/draft/export")
    def export_local_inline_program(body: inline_draft.RetainedExport):
        payload, _ = inline_draft.from_captures(service, body)
        name = "parallel" if body.parallel_archive_sha256 is not None else "inline"
        return Response(
            payload,
            media_type="application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="{name}-reheat-draft.moi"'},
        )

    @router.post("/inline-sequence/grouped/observe")
    async def inspect_grouped_program(body: grouped_readback.GroupedReadback):
        return await grouped_readback.observe(service, body)

    @router.post("/inline-sequence/grouped/valve/review")
    async def review_grouped_valve(body: grouped_valve.ValveReview):
        return await grouped_valve.review(service, body)

    @router.post("/inline-sequence/grouped/valve/observe")
    async def observe_valve_command(body: valve_observation.ValveObservation):
        return await valve_observation.observe(service, body)

    @router.post("/inline-sequence/grouped/valve/apply")
    async def apply_grouped_valve(body: grouped_valve.ValveApply):
        return await service.apply_reviewed(
            body, default_edit=False, inline_kind=grouped_valve.KIND
        )

    @router.post("/inline-sequence/grouped/review")
    async def review_grouped_inline_observation(body: inline_grouped.GroupedReview):
        return await inline_grouped.review(service, body)

    @router.post("/inline-sequence/grouped/apply")
    async def apply_grouped_inline_observation(body: inline_grouped.GroupedApply):
        return await service.apply_reviewed(
            body, default_edit=False, inline_kind=inline_grouped.KIND
        )

    @router.post("/inline-sequence/observe/review")
    async def review_inline_shadow(body: inline_shadow.ShadowReview):
        return await inline_shadow.review(service, body)

    @router.post("/inline-sequence/observe/apply")
    async def apply_inline_shadow(body: inline_shadow.ShadowApply):
        return await service.apply_reviewed(
            body, default_edit=False, inline_kind=inline_shadow.KIND
        )

    @router.post("/inline-monitor/fan-totals/review")
    async def review_fan_totals(body: fan_totals.FanTotalsReview):
        return await fan_totals.review(service, body)

    @router.post("/inline-monitor/fan-totals/copy")
    async def copy_fan_totals(body: fan_copy.CopyRequest):
        payload = await fan_copy.export(service, body)
        return Response(
            payload,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": 'attachment; filename="fan-history-draft.moi"',
                "Cache-Control": "no-store",
                "X-Application-SHA256": sha(payload),
            },
        )

    @router.post("/inline-monitor/review")
    async def review_inline_monitor(body: inline_monitor.ClockMonitorReview):
        return await inline_monitor.review(service, body)

    @router.post("/inline-monitor/observe")
    async def observe_inline_window(body: window_observation.ObserveWindow):
        return await window_observation.observe(service, body)

    @router.post("/inline-monitor/apply")
    async def apply_inline_monitor(body: inline_monitor.MonitorApply):
        return await service.apply_reviewed(
            body, default_edit=False, inline_kind=inline_monitor.KIND
        )

    @router.post("/application-restore/source")
    def inspect_restore_source(body: RestoreSource):
        return service.restore_source(body.model_dump())[1]

    @router.post("/application-restore/export")
    def export_restore_source(body: RestoreExport):
        output, report = service.restore_source(
            body.model_dump(include=set(RestoreSource.model_fields))
        )
        if body.source_evidence_sha256 != report["evidence_sha256"]:
            raise ValueError("The retained restore image changed; inspect its source again.")
        return Response(
            output,
            media_type="application/octet-stream",
            headers={
                "X-BMS-Restore-Source": body.restore_capture_id,
                "X-BMS-Restore-Snapshot": body.restore_snapshot_sha256,
                "X-BMS-Restore-Review": report["evidence_sha256"],
                "X-BMS-Artifact-SHA256": report["compilation"]["compiled_sha256"],
            },
        )

    @router.post("/application-restore/preview")
    async def preview_restore(body: RestorePreview):
        return await service.preview_snapshot_restore(**body.model_dump())

    @router.post("/application-restore/apply")
    async def apply_restore(body: RestoreApply):
        return await service.apply_snapshot_restore(**body.model_dump())

    @router.post("/point-name/source")
    async def point_name_source(body: PointNameSource):
        return service.point_name_source(**body.model_dump())

    @router.get("/input/sources")
    def input_sources():
        return service.input_sources()

    @router.post("/input/source")
    def input_source(body: InputLocalSource):
        return service.input_source(**body.model_dump())

    @router.post("/input/encoded-terminal/source")
    def encoded_analog_input_source(body: InputLocalSource):
        return service.encoded_analog_input_source(**body.model_dump())

    @router.post("/input/binary-terminal/source")
    def binary_input_source(body: InputLocalSource):
        return service.binary_input_source(**body.model_dump())

    @router.post("/input/support")
    async def input_support(body: InputSupport):
        return await service.input_support(**body.model_dump())

    @router.post("/input/copy/preview")
    def preview_input_copy(body: InputCopy):
        return service.input_copy(**body.model_dump())[1]

    @router.post("/input/copy/export")
    def export_input_copy(body: InputCopy):
        if body.expected_review_sha256 is None:
            raise ValueError("Review the local input copy before export.")
        data, _ = service.input_copy(**body.model_dump())
        return Response(
            data,
            media_type="application/octet-stream",
            headers={"Content-Disposition": "attachment; filename=native-input-copy.moi"},
        )

    @router.post("/input/preview")
    async def preview_input(body: InputPreview):
        return await service.preview_input(**body.model_dump())

    @router.post("/input/binary-terminal/recovery/prepare")
    def prepare_binary_terminal_recovery(body: DefaultRecoveryPrepare):
        return NativeBinaryTerminalRecovery(NativeBackupRecords(service.storage)).prepare(
            body.model_dump()
        )

    @router.post("/input/binary-terminal/recovery/preview")
    async def preview_binary_terminal_recovery(body: BinaryTerminalRecoveryPreview):
        return await service.preview_binary_terminal_recovery(**body.model_dump())

    @router.post("/input/encoded-terminal/recovery/prepare")
    def prepare_encoded_analog_recovery(body: DefaultRecoveryPrepare):
        return NativeEncodedAnalogRecovery(NativeBackupRecords(service.storage)).prepare(
            body.model_dump()
        )

    @router.post("/input/encoded-terminal/recovery/preview")
    async def preview_encoded_analog_recovery(body: EncodedAnalogRecoveryPreview):
        return await service.preview_encoded_analog_recovery(**body.model_dump())

    @router.post("/input/terminal-recovery/prepare")
    def prepare_terminal_recovery(body: DefaultRecoveryPrepare):
        return NativeTerminalRecovery(NativeBackupRecords(service.storage)).prepare(
            body.model_dump()
        )

    @router.post("/input/terminal-recovery/preview")
    async def preview_terminal_recovery(body: TerminalRecoveryPreview):
        return await service.preview_terminal_recovery(**body.model_dump())

    @router.post("/input/apply")
    async def apply_input(body: InputApply):
        return await service.apply_input(**body.model_dump())

    @router.post("/point-name/preview")
    async def preview_point_name(body: PointNamePreview):
        return await service.preview_point_name(**body.model_dump())

    @router.post("/point-name/apply")
    async def apply_point_name(body: PointNameApply):
        return await service.apply_point_name(**body.model_dump())

    @router.post("/apply")
    async def apply(body: NativeApply):
        return await service.apply(**body.model_dump())

    @router.post("/name/recovery/prepare")
    def prepare_name_recovery(body: DefaultRecoveryPrepare):
        return service.name_recovery.prepare(body.model_dump())

    @router.post("/point-name/recovery/prepare")
    def prepare_point_name_recovery(body: DefaultRecoveryPrepare):
        return service.point_name_recovery.prepare(body.model_dump())

    @router.post("/name/recovery/source")
    def name_recovery_source(body: BackupInspectionSource):
        return service.name_recovery.source(body.model_dump())

    @router.post("/name/recovery/preview")
    async def preview_name_recovery(body: NativeNameRecoveryPreview):
        return await service.preview_name_recovery(**body.model_dump())

    @router.post("/instance/recovery/source")
    def instance_recovery_source(body: BackupInspectionSource):
        return service.instance_recovery.source(body.model_dump())

    @router.post("/instance/recovery/prepare")
    def prepare_instance_recovery(body: DefaultRecoveryPrepare):
        return service.instance_recovery.prepare(body.model_dump())

    @router.post("/instance/recovery/preview")
    async def preview_instance_recovery(body: NativeInstanceRecoveryPreview):
        return await service.preview_instance_recovery(**body.model_dump())

    @router.post("/signal-default/transfer/preview")
    async def preview_default(body: DefaultTransferPreview):
        return await service.preview_default(**body.model_dump())

    @router.post("/signal-default/recovery/prepare")
    def prepare_default_recovery(body: DefaultRecoveryPrepare):
        return service.default_recovery.prepare(body.model_dump())

    @router.post("/signal-default/transfer/apply")
    async def apply_default(body: DefaultTransferApply):
        return await service.apply_default(**body.model_dump())

    @router.post("/boolean-default/transfer/preview")
    async def preview_boolean_default(body: BooleanTransferPreview):
        return await service.preview_boolean_default(**body.model_dump())

    @router.post("/boolean-default/recovery/prepare")
    def prepare_boolean_recovery(body: DefaultRecoveryPrepare):
        return service.boolean_recovery.prepare(body.model_dump())

    @router.post("/boolean-default/transfer/apply")
    async def apply_boolean_default(body: DefaultTransferApply):
        return await service.apply_boolean_default(**body.model_dump())

    @router.post("/enum-default/transfer/preview")
    async def preview_enum_default(body: EnumTransferPreview):
        return await service.preview_enum_default(**body.model_dump())

    @router.post("/enum-default/transfer/apply")
    async def apply_enum_default(body: DefaultTransferApply):
        return await service.apply_enum_default(**body.model_dump())

    @router.post("/enum-default/recovery/prepare")
    def prepare_enum_recovery(body: DefaultRecoveryPrepare):
        return service.enum_recovery.prepare(body.model_dump())

    @router.post("/wire-source/transfer/preview")
    async def preview_wire(body: WireTransferPreview):
        return await service.preview_wire(**body.model_dump())

    @router.post("/default-batch/transfer/preview")
    async def preview_default_batch(body: BatchTransferPreview):
        return await service.preview_default_batch(**body.model_dump())

    @router.post("/default-batch/recovery/prepare")
    def prepare_default_batch_recovery(body: DefaultRecoveryPrepare):
        return service.default_batch_recovery.prepare(body.model_dump())

    @router.post("/default-batch/result/compare")
    def compare_default_batch_result(body: DefaultRecoveryPrepare):
        return NativeDefaultBatchResultMatch(service.default_batch_recovery.records).compare(
            body.model_dump()
        )

    @router.post("/default-batch/result/evidence")
    def export_default_batch_evidence(body: BatchEvidenceExport):
        return NativeDefaultBatchEvidence(service.default_batch_recovery.records).response(
            body.model_dump()
        )

    @router.post("/default-batch/transfer/apply")
    async def apply_default_batch(body: BatchTransferApply):
        return await service.apply_default_batch(**body.model_dump())

    @router.post("/default-wire/transfer/preview")
    async def preview_default_wire(body: CombinedTransferPreview):
        return await service.preview_default_wire(**body.model_dump())

    @router.post("/default-wire/transfer/apply")
    async def apply_default_wire(body: CombinedTransferApply):
        return await service.apply_default_wire(**body.model_dump())

    @router.post("/execution-order/transfer/preview")
    async def preview_order(body: OrderTransferPreview):
        return await service.preview_order(**body.model_dump())

    @router.post("/execution-order/transfer/apply")
    async def apply_order(body: OrderTransferApply):
        return await service.apply_order(**body.model_dump())

    @router.post("/matching-connection/transfer/preview")
    async def preview_connection(body: ConnectionTransferPreview):
        return await service.preview_connection(**body.model_dump())

    @router.post("/matching-connection/transfer/apply")
    async def apply_connection(body: ConnectionTransferApply):
        return await service.apply_connection(**body.model_dump())

    @router.post("/wire-source/recovery/prepare")
    def prepare_wire_recovery(body: DefaultRecoveryPrepare):
        return service.wire_recovery.prepare(body.model_dump())

    @router.post("/wire-source/transfer/apply")
    async def apply_wire(body: WireTransferApply):
        return await service.apply_wire(**body.model_dump())

    @router.post("/cancel")
    async def cancel(body: InstanceCancel):
        return service.cancel(body.operation_id)

    @router.post("/readback")
    async def readback(body: NativeReadback):
        return await service.reconcile(**body.model_dump())

    @router.get("/receipts/{identifier}")
    def receipt(identifier: str):
        return service.storage.receipt(identifier)

    @router.get("/backups/{identifier}")
    def backup(identifier: str):
        return Response(
            service.storage.export(identifier),
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="native-backup-{identifier}.zip"'
            },
        )

    return router
