"""Review a source-built, observation-only graph through the existing native writer."""

import asyncio
import copy
import math
import time
from datetime import UTC, datetime, timedelta
from typing import Literal

from bacpypes3.object import Object
from bacpypes3.primitivedata import Boolean, Enumerated, ObjectIdentifier, Real, Unsigned
from pydantic import Field, StrictBool

from . import native_heating_flow_handoff as flow_hold
from . import native_parallel_history as history
from .application_preservation import runtime_parameter_changes
from .application_store import PROFILE as APPLICATION_PROFILE
from .application_store import utc
from .device_details import DeviceDetailsRequest
from .models import StrictModel
from .moi_identity import MoiIdentity, seal, sha
from .moi_parameters import ParameterApplication
from .native_inline_local_occupancy import MODULE
from .native_inline_monitor import FIRMWARE, MODELS, PROFILE, compile_monitor
from .native_snapshot_restore import Hash, Identifier, fresh_current, qualify_restore_counters
from .property_evidence import PropertyEvidence, ReadBudget


class MonitorReview(DeviceDetailsRequest):
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    capture_id: Identifier
    snapshot_sha256: Hash
    first_instance: int = Field(strict=True, ge=1, le=4194302)


class ClockMonitorReview(MonitorReview):
    fan_history_binding_sha256: Hash | None = None
    parallel_fan: StrictBool = False
    local_unoccupied_module: str | None = Field(default=None, pattern=MODULE)
    paired_allocation_reads: StrictBool = False
    sample_register: StrictBool = False
    activity_input: StrictBool = False
    register_source: Literal["countdown", "supply-airflow"] = "countdown"
    pulse_witness: StrictBool = False
    window_probe: Literal["off", "airflow-edge", "clock-30", "airflow-30"] = "off"
    compact_window: StrictBool = False
    scheduled_reissue_object: str | None = Field(
        default=None, pattern=r"^multi-state-value,(0|[1-9][0-9]{0,6})$"
    )
    auto_reissue_object: str | None = Field(
        default=None, pattern=r"^multi-state-value,(0|[1-9][0-9]{0,6})$"
    )


def reviewed_window(compilation):
    return compilation.get("window_probe", {}).get("mode", "off")


def reviewed_compact(compilation):
    return compilation.get("window_probe", {}).get("sum_inputs") == 3


def reviewed_register_source(compilation):
    return (
        "supply-airflow"
        if "airflow_source" in compilation.get("sampling_register", {})
        else "countdown"
    )


def reviewed_pulse(compilation):
    return "retriggerable_timer" in compilation.get("sampling_register", {})


class MonitorApply(StrictModel):
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{32}$")
    review_sha256: Hash
    monitor_confirmed: StrictBool
    fan_history_confirmed: StrictBool = False
    application_transfer_confirmed: StrictBool
    recover_missing_file_reply: StrictBool = False


def allocation_scope():
    return {
        "scope": "Internal monitor objects at the selected station",
        "devices": [],
        "checked_at": utc(),
        "allocation_required": True,
    }


async def operating_state(
    native, session, identity, compilation, *, clock_monitor=False, grouped_observation=False
):
    device = identity["device"]
    from .native_reheat_60_pilot import observation

    firmware = identity["firmware-revision"]
    fx_fan = grouped_observation and observation(identity, compilation)
    from .native_inline_window import compact_diagnostic

    # The full shadow and valve workflows share this I/O check. Keep them
    # outside both of the output-independent release-6.2.2.6 profiles.
    observed_clock = (
        clock_monitor
        and firmware == "6.2.2.6"
        and compilation.get("profile") == PROFILE
        and "floating_valve" not in compilation
        and "sampling_register" not in compilation
        and ("window_probe" not in compilation or compact_diagnostic(compilation))
    )
    grouped = (
        grouped_observation
        and firmware == "6.2.2.6"
        and compilation.get("shadow") is True
        and compilation.get("old_wires_replaced") == 0
        and "floating_valve" not in compilation
        and compilation.get("activity_layout", {}).get("record_order") == "parent-first"
    )
    if identity["model-name"] not in MODELS or (
        firmware != FIRMWARE and not (observed_clock or grouped or fx_fan)
    ):
        raise ValueError("This controller model and firmware have no matching monitor profile.")
    if int(await native.path._read(session, device, "system-status")) != 0:
        raise ValueError("The selected controller must be operational.")
    points = compilation["points"]
    expect = {
        "pressure": ("DA-VP", 58),
        "duct": ("DA-T", 64),
        "flow": ("SA-F", 84),
        "valve": ("HTG-O", 98),
        "damper": ("DPR-O", 98),
    }
    readings = {}
    for key, (name, unit) in expect.items():
        obj = points[key]
        if (
            str(await native.path._read(session, obj, "object-name")) != name
            or int(await native.input_atomic(session, obj, 117, Enumerated)) != unit
            or bool(await native.input_atomic(session, obj, 81, Boolean))
            or int(await native.input_atomic(session, obj, 103, Enumerated)) != 0
        ):
            raise ValueError(f"The selected {key} has a different identity, units or quality.")
        value = float(await native.input_atomic(session, obj, 85, Real))
        if not math.isfinite(value):
            raise ValueError(f"The selected {key} returned a nonfinite reading.")
        readings[key] = value
    if bool(await native.input_atomic(session, points["flow"], 3368, Boolean)):
        raise ValueError("Airflow must be out of test mode.")
    valve_terminal = "CO OUT4"
    floating = compilation.get("floating_valve")
    if floating is not None:
        valve = points["valve"]
        first = int(await native.input_atomic(session, valve, 990, Unsigned))
        second = int(await native.input_atomic(session, valve, 991, Unsigned))
        stroke = float(await native.input_atomic(session, valve, 3478, Real))
        if [first, second] != floating["terminals"] or stroke != floating["stroke_seconds"]:
            raise ValueError(
                "The live floating valve terminals or stroke time differ from the capture."
            )
        valve_terminal = f"BO OUT{first},BO OUT{second}"
    for key, terminal in (("valve", valve_terminal), ("damper", "BO1-Int,BO2-Int")):
        obj = points[key]
        slots = list(await native.path._read(session, obj, "priority-array"))
        if (
            str(await native.path._read(session, obj, "device-type")) != terminal
            or len(slots) != 16
            or any(getattr(s, "_choice", None) != "null" for s in slots[:15])
        ):
            raise ValueError(f"The {key} terminal has changed or a command is active.")
    fan = {key for key in ("fan_status", "fan_command") if key in points}
    if fan or "parallel_fan" in compilation:
        from .native_heat_proof import zone_floating
        from .native_inline_grouped import PROFILE as grouped_profile
        from .native_parallel_observation import fan_at_rest

        trial = (
            clock_monitor
            and compilation.get("profile") == PROFILE
            and compact_diagnostic(compilation)
        )
        drawing = (
            grouped_observation
            and compilation.get("profile") == grouped_profile
            and compilation.get("shadow") is True
            and compilation.get("controls_outputs") is False
            and compilation.get("old_wires_replaced") == 0
            and compilation.get("activity_layout", {}).get("record_order") == "parent-first"
        )
        relay = compilation.get("heat_proof") == "fan-command"
        if relay and not (
            drawing
            and compilation.get("zone_state") is True
            and floating is None
            and fan == {"fan_command"}
        ):
            raise ValueError("A relay-only fan needs the reviewed zone observation.")
        if (
            not (trial or drawing)
            or compilation.get("parallel_fan") is not True
            or len(fan) != (1 if relay else 2)
            or (
                floating is not None
                and not (
                    drawing
                    and zone_floating(compilation)
                    and floating == compilation["valve_wiring"]["floating_valve"]
                )
            )
            or "sampling_register" in compilation
        ):
            raise ValueError("An explicit parallel fan observation is required.")
        if readings["valve"] != 0 or readings["damper"] != 0:
            raise ValueError("Wait for the parallel valve and damper commands to be at rest.")
        readings.update(await fan_at_rest(native, session, points, command_only=relay))
    return readings


async def confirm_individual_absence(native, session, points):
    reader = PropertyEvidence(native.path, identify_local_timeouts=True)
    for point in points:
        # Recheck a lost read of this exact slot. Only the final attributed
        # unknown-object reply can establish its absence.
        budget = ReadBudget(max_requests=2, max_bytes=128 * 1024)
        _, row = await reader.read(session, budget, point, 75, Object, timeout=native.files.timeout)
        if row["status"] == "timeout" or (
            row["status"] == "native_error"
            and row["request_diagnostics"].get("local_no_response") is True
        ):
            first_invoke = row["invoke_id"]
            _, row = await reader.read(
                session, budget, point, 75, Object, timeout=native.files.timeout
            )
            if first_invoke is not None and row["invoke_id"] == first_invoke:
                raise ValueError("Allocation retry reused the original transaction.")
        error = row.get("native_error") or {}
        if (
            row["status"] != "native_error"
            or not row.get("transport_evidence")
            or error.get("errorClass", {}).get("value") != 1
            or error.get("errorCode", {}).get("value") != 31
        ):
            detail = row.get("error") or row["status"]
            raise ValueError(f"The controller did not confirm that {point} is unused ({detail}).")


async def confirm_paired_absence(native, session, points):
    """Stagger at most two individual reads. No command, capture or transfer runs here."""
    if not points or len(set(points)) != len(points):
        raise ValueError("Provide distinct identifiers for a paired verification.")
    if getattr(session["app"], "mstp_link", None) is not None:
        raise ValueError("Use individual allocation reads on a direct serial connection.")
    for offset in range(0, len(points), 2):
        # Each single-slot reader still requires an attributed unknown-object
        # response. It can retry only its own lost read, inside this group.
        tasks = []
        try:
            async with asyncio.TaskGroup() as group:
                tasks.append(
                    group.create_task(
                        confirm_individual_absence(native, session, points[offset : offset + 1])
                    )
                )
                if offset + 1 < len(points):
                    await asyncio.sleep(0.12)
                    tasks.append(
                        group.create_task(
                            confirm_individual_absence(
                                native, session, points[offset + 1 : offset + 2]
                            )
                        )
                    )
        except ExceptionGroup as exc:
            # TaskGroup has retired both requests and their UDP evidence hooks.
            # A valid response to the sibling request cannot clear this slot.
            raise ValueError(f"Paired identifier check failed. {exc.exceptions[0]}") from exc
        # Independently cancelled children do not cause TaskGroup to raise.
        for task in tasks:
            if task.cancelled():
                raise ValueError("An identifier read was cancelled before confirming absence.")
            task.result()


async def check_allocations(native, session, identity, compilation, *, paired=False):
    readings = await operating_state(native, session, identity, compilation, clock_monitor=True)
    floor = int(await native.input_atomic(session, identity["device"], 787, Unsigned))
    points = compilation["added_objects"]
    if len(set(points)) != len(points):
        raise ValueError("The monitor includes a repeated object identifier.")
    if min(int(ObjectIdentifier(p)[1]) for p in points) < floor:
        raise ValueError(
            f"The selected controller reserves lower instances. Choose a first instance of {floor} or higher."
        )
    result = {"allocator": floor, "confirmed_absent": len(points), "values": readings}
    if "window_probe" in compilation:
        from .native_inline_window import check_capacity

        result["capacity"] = await check_capacity(native, session, identity, compilation)
    if paired:
        if reviewed_window(compilation) not in ("clock-30", "airflow-30"):
            raise ValueError("Paired allocation checks require a full window diagnostic.")
        await confirm_paired_absence(native, session, points)
        result["paired_allocation_reads"] = True
    else:
        await confirm_individual_absence(native, session, points)
    if "window_probe" in compilation:
        # One read per object can take several minutes on a routed trunk.
        # The original quality and priority readings may no longer be current.
        if (await native.identity(session, identity["device"]))[0] != identity:
            raise ValueError("The controller changed during the window allocation check.")
        current = await check_capacity(native, session, identity, compilation)
        limit = int(await native.input_atomic(session, identity["device"], 787, Unsigned))
        if limit != floor or any(
            current[k] != result["capacity"][k] for k in ("allocated", "maximum")
        ):
            raise ValueError("The controller allocation changed during the window check.")
        result["capacity"] = current
        result["values"] = await operating_state(
            native, session, identity, compilation, clock_monitor=True
        )
    return result


async def guard_network_commands(
    native, session, identity, files, root, options=None, *, grouped_observation=False
):
    """A program restart can clear a supervisory command even when its fallback matches."""
    from .native_parallel_totals import supports_command_zone
    from .native_reheat_60_pilot import identity_matches

    window = grouped_observation or getattr(options, "window_probe", "off") != "off"
    fx_fan = (
        grouped_observation
        and identity_matches(identity)
        and getattr(options, "parallel_fan", False)
    )
    reissue = getattr(options, "scheduled_reissue_object", None)
    local = getattr(options, "local_unoccupied_module", None)
    # Require the same explicit binding and re-read the live effective output
    # on both stages. A Not Set network value alone cannot establish the fallback.
    fx_grouped_fallback = (
        grouped_observation
        and getattr(options, "parallel_fan", False) is True
        and identity["firmware-revision"] == "6.2.2.6"
        and supports_command_zone(identity)
        and not getattr(options, "auto_reissue_object", None)
    )
    if local and (
        not reissue
        or (identity["firmware-revision"] != FIRMWARE and not fx_fan and not fx_grouped_fallback)
        or not (
            grouped_observation
            or getattr(options, "window_probe", "off") in ("airflow-30", "clock-30")
        )
    ):
        raise ValueError(
            "A local fallback needs a scheduled input and a full window or grouped drawing."
        )
    auto = getattr(options, "auto_reissue_object", None)
    compact = getattr(options, "compact_window", False) and getattr(
        options, "window_probe", "off"
    ) in ("clock-30", "airflow-30")
    second_clock = (
        identity["firmware-revision"] == "6.2.2.6"
        and (not window or compact or grouped_observation)
        and not getattr(options, "sample_register", False)
    )
    parallel_handoff = (
        grouped_observation
        and identity["firmware-revision"] == FIRMWARE
        and getattr(options, "parallel_fan", False)
        and not local
        and not getattr(options, "sample_register", False)
    )
    hold = flow_hold.selection(options)
    if hold and (not parallel_handoff or identity.get("model-name") != "MS-VMA1630-0"):
        raise ValueError("This controller cannot coordinate a heating flow restart.")
    if auto and (not (second_clock or parallel_handoff) or not reissue or auto == reissue):
        raise ValueError(
            "Select separate schedule and Auto inputs on a supported clock or parallel program."
        )
    if reissue and not (
        second_clock or fx_fan or window and identity["firmware-revision"] == FIRMWARE
    ):
        raise ValueError("Scheduled reissue requires the proportional window observation profile.")
    if identity["firmware-revision"] != "6.2.2.6" and not window:
        return
    app = MoiIdentity(files[3])
    read = app.reader.scalar
    types = {526: 2, 528: 19, 530: 5}
    seen = set()
    active = []
    fallback = None
    for record in app.records:
        kind = record["class_id"]
        if kind not in types:
            continue
        ref = read(record, 32527)
        if not isinstance(ref, str):
            raise ValueError("A network input has an unreadable native reference.")
        if ref.rpartition(".")[0] != root:
            continue
        flags = (read(record, 3807), read(record, 2567))
        if any(flag is False for flag in flags):
            continue
        oid, name = read(record, 75), read(record, 2390)
        if (
            any(flag is not True for flag in flags)
            or not oid
            or not name
            or oid in seen
            or int(ObjectIdentifier(oid)[0]) != types[kind]
        ):
            raise ValueError("A root network input could not be identified for the restart.")
        seen.add(oid)
        if str(await native.path._read(session, oid, "object-name")) != name:
            raise ValueError("A live network input differs from the captured program.")
        slots = list(await native.path._read(session, oid, "priority-array"))
        if len(slots) != 16 or any(getattr(s, "_choice", None) is None for s in slots):
            raise ValueError(f"Cannot verify all command priorities on {name}.")
        occupied = [str(i) for i, slot in enumerate(slots, 1) if slot._choice != "null"]
        if oid == reissue:
            from .native_inline_window import check_unoccupied

            if local:
                from .native_inline_local_occupancy import binding, confirm

                selected = binding(files, root, oid, local)
                fallback = await confirm(native, session, selected, slots)
            else:
                await check_unoccupied(native, session, oid, name, slots)
            continue
        if hold and oid == hold.object:
            if kind != 526 or name != flow_hold.NAME or read(record, 117) != 84:
                raise ValueError("Select the captured heating flow input in CFM.")
            state = await flow_hold.inspect(native, session, hold, slots)
            if state["status"] != "present":
                raise ValueError("The coordinated priority 8 heating flow changed.")
            continue
        if oid == auto:
            from .native_inline_handoff import check_auto

            await check_auto(native, session, oid, name, slots)
            continue
        if occupied:
            active.append(f"{name} (priority {', '.join(occupied)})")
    if hold and hold.object not in seen:
        raise ValueError("The heating flow hold is absent from the captured network inputs.")
    if reissue and reissue not in seen:
        raise ValueError("The scheduled reissue point is absent from the captured network inputs.")
    if auto and auto not in seen:
        raise ValueError("The Auto point is absent from the captured network inputs.")
    if active:
        raise ValueError(
            "A restart could clear active network input commands: "
            + "; ".join(active)
            + ". Coordinate release and reissue with their original owners before commissioning."
        )

    return fallback


async def review(native, options):
    from .native_applications import PLAN_SECONDS, backup_effects

    async with native.operation(options.operation_id, "review-inline-monitor"):
        native.available(options)
        binding = getattr(options, "fan_history_binding_sha256", None)
        if binding is not None and (
            not options.parallel_fan or options.window_probe not in ("clock-30", "airflow-30")
        ):
            raise ValueError("Fan history requires a parallel clock or airflow observation.")
        capture, files = native.check_capture(options)
        if capture["evidence_sha256"] != options.snapshot_sha256:
            raise ValueError("The retained physical backup changed. Review the current capture.")
        request = {
            "restore_capture_id": options.capture_id,
            "restore_snapshot_sha256": options.snapshot_sha256,
        }
        _, recovery = native.restore_source(request)
        from .native_snapshot_restore import require_restore_source

        require_restore_source(recovery)
        with_register = isinstance(options, ClockMonitorReview) and options.sample_register
        activity_input = isinstance(options, ClockMonitorReview) and options.activity_input
        register_source = getattr(options, "register_source", "countdown")
        pulse_witness = getattr(options, "pulse_witness", False)
        window = getattr(options, "window_probe", "off")
        out, compilation = compile_monitor(
            files,
            options.first_instance,
            allow_floating=True,
            sample_register=with_register,
            activity_input=activity_input,
            register_source=register_source,
            pulse_witness=pulse_witness,
            window_probe=window,
            compact_window=getattr(options, "compact_window", False),
            parallel_fan=getattr(options, "parallel_fan", False),
        )
        config, app = copy.deepcopy(native.bacnet.config), native.bacnet.require()
        async with native.path._path(options) as session:
            PropertyEvidence.pin(session, options.router)
            identity, _ = await native.identity(session, options.device)
            if identity != capture["identity"]:
                raise ValueError(
                    "The current controller differs from the selected original backup."
                )
            guard = await check_allocations(
                native,
                session,
                identity,
                compilation,
                paired=getattr(options, "paired_allocation_reads", False),
            )
            fallback = await guard_network_commands(
                native, session, identity, files, compilation["root"], options
            )
            if fallback:
                guard["local_fallback"] = fallback
            if binding is not None:
                measurement, misses = await history.measure(
                    native, session, capture, files, binding
                )
                out, compilation = history.install(capture, files, measurement, out, compilation)
                guard["fan_history_missed_reads"] = misses
        instance = int(ObjectIdentifier(options.device)[1])
        body = dict(
            profile=APPLICATION_PROFILE,
            operation_profile=PROFILE,
            change_kind=KIND,
            target=native.target(options),
            identity=identity,
            old_instance=instance,
            new_instance=instance,
            old_name=identity["object-name"],
            new_name=identity["object-name"],
            capture_id=options.capture_id,
            snapshot_sha256=options.snapshot_sha256,
            application_sha256=sha(files[3]),
            static_parameters_sha256=sha(files[11]),
            compilation=compilation,
            live_review=guard,
            payload_sha256=sha(out),
            collision_check=allocation_scope(),
            recovery_source_sha256=recovery["evidence_sha256"],
            backup_effects=backup_effects(),
            can_apply=True,
            scope=(
                "Install internal sensor and timer observations"
                + (
                    " on an idle parallel fan box with verified relay and current input"
                    if compilation.get("parallel_fan")
                    else ""
                )
                + (
                    " carrying both measured fan counters and elapsed times into the diagnostic and its reviewed return image"
                    if binding is not None
                    else ""
                )
                + (" and a gated timing register" if with_register else "")
                + (" with a Float activity input" if activity_input else "")
                + (" and independent retriggerable timer observations" if pulse_witness else "")
                + (" and the " + window + " diagnostic" if window != "off" else "")
                + (
                    " using all 30 slots and three-input sums"
                    if reviewed_compact(compilation)
                    else ""
                )
                + (". Confirm clock samples separately" if window != "off" else "")
                + (
                    ". Coordinate priority 15 reissue on "
                    + options.scheduled_reissue_object
                    + " with the schedule owner and verify it after each restart"
                    if getattr(options, "scheduled_reissue_object", None)
                    else ""
                )
                + (
                    ". Coordinate priority 16 Auto reissue on "
                    + options.auto_reissue_object
                    + " with its owner. The diagnostic does not write these commands"
                    if getattr(options, "auto_reissue_object", None)
                    else ""
                )
                + (
                    " sampling the captured supply airflow in CFM"
                    if register_source == "supply-airflow"
                    else ""
                )
                + ". Existing control connections are preserved. Application transfer temporarily interrupts control."
            ),
            connector_config=config,
            created_at=utc(),
            expires_at=(datetime.now(UTC) + timedelta(seconds=PLAN_SECONDS)).isoformat(),
        )
        body.update(receipt_fields(options))
        return native.retain_plan(body, options, app, config)


def validate_review(plan):
    body = plan["body"]
    if (
        body.get("operation_profile") != PROFILE
        or seal(body) != plan["digest"]
        or body.get("first_instance") != plan["options"].first_instance
        or not isinstance(body.get("compilation"), dict)
        or body.get("parallel_fan", False) is not getattr(plan["options"], "parallel_fan", False)
        or body["compilation"].get("parallel_fan", False) is not body.get("parallel_fan", False)
        or body["compilation"].get("fan_history", {}).get("copy_binding_sha256")
        != getattr(plan["options"], "fan_history_binding_sha256", None)
        or ("sampling_register" in body["compilation"])
        != getattr(plan["options"], "sample_register", False)
        or ("register_input_activity" in body["compilation"])
        != getattr(plan["options"], "activity_input", False)
        or reviewed_register_source(body["compilation"])
        != getattr(plan["options"], "register_source", "countdown")
        or reviewed_pulse(body["compilation"]) != getattr(plan["options"], "pulse_witness", False)
        or reviewed_window(body["compilation"]) != getattr(plan["options"], "window_probe", "off")
        or reviewed_compact(body["compilation"])
        != getattr(plan["options"], "compact_window", False)
        or body.get("paired_allocation_reads", False)
        is not getattr(plan["options"], "paired_allocation_reads", False)
        or body.get("live_review", {}).get("paired_allocation_reads", False)
        is not getattr(plan["options"], "paired_allocation_reads", False)
        or body.get("scheduled_reissue_object")
        != getattr(plan["options"], "scheduled_reissue_object", None)
        or body.get("local_unoccupied_module")
        != getattr(plan["options"], "local_unoccupied_module", None)
        or body.get("auto_reissue_object") != getattr(plan["options"], "auto_reissue_object", None)
    ):
        raise ValueError("The exact monitor review has changed. Review again.")


def fresh_compile(native, body, files):
    reviewed, before = native.storage.load(body["capture_id"])
    if reviewed["evidence_sha256"] != body["snapshot_sha256"]:
        raise ValueError("The reviewed original backup has changed.")
    fresh_current(before, files)
    out, report = compile_monitor(
        files,
        body["first_instance"],
        allow_floating="floating_valve" in body["compilation"],
        sample_register="sampling_register" in body["compilation"],
        activity_input="register_input_activity" in body["compilation"],
        register_source=reviewed_register_source(body["compilation"]),
        pulse_witness=reviewed_pulse(body["compilation"]),
        window_probe=reviewed_window(body["compilation"]),
        compact_window=reviewed_compact(body["compilation"]),
        parallel_fan=body.get("parallel_fan", False),
    )
    return history.monitor(body, reviewed, files, out, report)


def reconstruct(native, intent):
    return reconstruct_stored(native.storage, intent)


def reconstruct_stored(storage, intent):
    if intent.get("operation_profile") != PROFILE or intent.get("monitor_confirmed") is not True:
        raise ValueError("The monitor receipt has no matching confirmed operation.")
    _, files = storage.load(intent["backup_id"])
    out, report = compile_monitor(
        files,
        intent["first_instance"],
        preserve_root_layout=intent["compilation"].get("root_layout_version") == 2,
        allow_floating="floating_valve" in intent["compilation"],
        sample_register="sampling_register" in intent["compilation"],
        activity_input="register_input_activity" in intent["compilation"],
        register_source=reviewed_register_source(intent["compilation"]),
        pulse_witness=reviewed_pulse(intent["compilation"]),
        window_probe=reviewed_window(intent["compilation"]),
        compact_window=reviewed_compact(intent["compilation"]),
        window_revision=intent["compilation"].get("window_probe", {}).get("revision", 1),
        parallel_fan=intent.get("parallel_fan", False),
    )
    if "fan_history" in intent["compilation"]:
        history.confirm_recorded(intent, intent["compilation"]["fan_history"])
        capture, source_files = storage.load(intent["review_capture_id"])
        fresh_current(source_files, files)
        out, report = history.monitor(intent, capture, files, out, report)
    elif "fan_history_confirmed" in intent:
        raise ValueError("The recorded fan history is missing.")
    if (
        report != intent["compilation"]
        or sha(out) != intent["payload_sha256"]
        or sha(MoiIdentity(out).data) != intent["native_payload_sha256"]
    ):
        raise ValueError("The monitor receipt differs from its fresh original backup.")
    return out


def verify(native, intent, files):
    output = reconstruct(native, intent)
    actual = MoiIdentity(files[3])
    if actual.data != MoiIdentity(output).data:
        raise ValueError("The complete application differs from the reviewed monitor.")
    parameters = ParameterApplication(files[3], files[11], files[12])
    matched, counters, calculated = runtime_parameter_changes(actual, parameters)
    qualify_restore_counters(files, counters)
    return {
        "native_graph_verified": True,
        "saved_parameters_verified": matched["matched_parameters"],
        "runtime_counter_changes": counters,
        "device_calculated_changes": calculated,
        "runtime_sampling_verified": False,
    }


async def _observe_clock(native, session, intent):
    """Read the installed timer's downstream value without polling the timer itself."""
    witness = intent["compilation"]["clock_witness"]
    evidence = {"object": witness, "status": "unconfirmed", "samples": [], "read_only": True}
    try:
        if int(await native.input_atomic(session, witness, 103, Enumerated)) != 0:
            raise ValueError("The installed clock witness reports unreliable data.")
        start = time.monotonic()
        for index in range(6):
            await asyncio.sleep(max(0, start + index - time.monotonic()))
            before = time.monotonic() - start
            value = float(await native.input_atomic(session, witness, 85, Real))
            after = time.monotonic() - start
            if not value.is_integer() or not 0 <= value <= 60 or after >= 30:
                raise ValueError("The clock value or read window is outside the diagnostic range.")
            evidence["samples"].append(
                {"requested": before, "received": after, "seconds": int(value)}
            )
        if int(await native.input_atomic(session, witness, 103, Enumerated)) != 0:
            raise ValueError("The clock witness became unreliable during observation.")
        if (
            await native.instances._identity(session, intent["identity"]["device"])
            != intent["identity"]
        ):
            raise ValueError("The controller identity changed during clock observation.")
        samples = evidence["samples"]
        if len({r["seconds"] % 60 for r in samples}) == 1:
            evidence["status"] = "stationary"
            return evidence
        advance = 0
        for previous, current in zip(samples, samples[1:], strict=False):
            step = (previous["seconds"] - current["seconds"]) % 60
            low = current["requested"] - previous["received"] - 1
            high = current["received"] - previous["requested"] + 1
            if not low <= step <= high:
                raise ValueError("The downstream countdown differs from elapsed observation time.")
            advance += step
        first, last = samples[0], samples[-1]
        if (
            advance < 3
            or not last["requested"] - first["received"] - 1
            <= advance
            <= last["received"] - first["requested"] + 1
        ):
            raise ValueError("Insufficient elapsed countdown progression.")
        evidence.update(status="advancing", countdown_seconds=advance)
    except (ValueError, TimeoutError, OSError) as exc:
        evidence["error"] = (str(exc) or type(exc).__name__)[:256]
    return evidence


async def observe_execution(native, session, intent):
    evidence = await _observe_clock(native, session, intent)
    if intent.get("scheduled_reissue_object"):
        from .native_inline_handoff import observe_coordinated_inputs

        evidence["network_inputs"] = await observe_coordinated_inputs(native, session, intent)
    return evidence


KIND = "inline-monitor"
CONFIRMATION = "monitor_confirmed"
guard = check_allocations
scope = allocation_scope


def receipt_fields(options):
    result = {"first_instance": options.first_instance}
    if getattr(options, "parallel_fan", False):
        result["parallel_fan"] = True
    if getattr(options, "local_unoccupied_module", None):
        result["local_unoccupied_module"] = options.local_unoccupied_module
    if getattr(options, "paired_allocation_reads", False):
        result["paired_allocation_reads"] = True
    if getattr(options, "scheduled_reissue_object", None):
        result["scheduled_reissue_object"] = options.scheduled_reissue_object
    if getattr(options, "auto_reissue_object", None):
        result["auto_reissue_object"] = options.auto_reissue_object
    return result
