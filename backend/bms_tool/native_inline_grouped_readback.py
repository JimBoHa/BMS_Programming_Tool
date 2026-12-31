"""Observe a grouped proportional drawing without changing its control connections."""

import asyncio
import math
import struct
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Literal

from pydantic import ConfigDict, Field, StrictBool, field_validator, model_validator

from . import native_inline_activation as signals
from . import native_inline_grouped as grouped
from . import native_inline_handoff as handoff
from . import native_inline_monitor_transfer as monitor
from . import native_observation_reads as reads
from . import native_window_cadence as cadence
from . import native_window_log as log
from . import native_window_observation as observation
from . import native_window_registers as registers
from . import native_window_stamps as stamps
from .application_store import checked, utc
from .device_details import DeviceDetailsRequest
from .models import StrictModel
from .moi_identity import MoiIdentity, seal
from .native_discharge_response import STANDARD, response_for
from .native_snapshot_restore import Identifier
from .property_evidence import PropertyEvidence

PROFILE = "native-grouped-readback/1"


class GroupedReadback(DeviceDetailsRequest):
    operation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    receipt_id: Identifier
    recovered_valve_receipt_id: Identifier | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    method: Literal["registers", "aligned", "controller-time"] = "registers"
    recover_missing_file_reply: StrictBool = False
    max_extra_file_reads: int = Field(
        default=1, strict=True, ge=1, le=3, exclude_if=lambda v: v == 1
    )
    centered_registers: StrictBool = False
    late_samples: StrictBool = False
    airflow_indication: StrictBool = False
    verify_timer_durations: StrictBool = False
    include_network_inputs: StrictBool = False
    routed_valve_reads: StrictBool = False

    @model_validator(mode="after")
    def require_file_recovery(self):
        if self.max_extra_file_reads > 1 and not self.recover_missing_file_reply:
            raise ValueError("Additional grouped file reads require recover_missing_file_reply.")
        return self


def reviewed(native, options):
    record = native.storage.receipt(options.receipt_id)
    intent = record["intent"]
    outcome = record.get("latest_readback") or record["result"] or {}
    if (
        record["pending"]
        or intent["id"] != options.receipt_id
        or intent["target"] != native.target(options)
        or intent["identity"]["device"] != options.device
        or intent["change_kind"] != grouped.KIND
        or outcome.get("status") != "verified"
        or outcome.get("receipt_id") != intent["id"]
        or outcome.get("native_sha256") != intent["native_payload_sha256"]
        or outcome.get("operational") is not True
        or outcome.get("system_status") != 0
        or outcome.get("preservation", {}).get("native_graph_verified") is not True
        or outcome["preservation"].get("existing_control_connections_preserved") is not True
        or outcome["preservation"].get("controls_outputs") is not False
    ):
        raise ValueError("Select this station's verified grouped observation receipt.")
    return intent, grouped.reconstruct(native, intent)


def selection(image, graph):
    """Resolve actual blocks. Activity boundaries can repeat labels on port records."""
    app = MoiIdentity(image)
    runtime = graph["runtime"]
    added = set(graph["added_objects"])
    inventory = {}
    for record in app.records:
        cid = record["class_id"]
        if cid not in (558, 559, 560, 561, 562, 570):
            continue
        address = app.reader.scalar(record, 75)
        if address in added:
            name = app.reader.scalar(record, 2390)
            inventory.setdefault((cid, name), []).append(address)

    def block(cid, label, key=None):
        found = inventory.get((cid, "Inline " + label), [])
        if len(found) != 1 or (key and found[0] != runtime[key]):
            raise ValueError(f"Missing or ambiguous grouped signal for {label}.")
        return found[0]

    timer = [block(558, "elapsed time clock", "timer"), 1081]
    mean = [block(562, "complete 30-second mean", "mean"), 85]
    window = {
        "clock": timer,
        "phase": [block(562, "normalized second"), 85],
        "odd": [block(560, "odd clock sector"), 85],
        "even_track": [block(562, "even airflow"), 85],
        "odd_track": [block(562, "odd airflow"), 85],
        "sample": [block(562, "completed second"), 85],
        "mean": mean,
        "flow": [block(562, "valid flow or zero"), 85],
        "closing_clock": timer,
    }
    inputs = graph["new_avs"]
    control = {
        "clock": timer,
        "count": [block(562, "confirmed samples in complete window", "n_samples"), 85],
        "ready": [block(558, "complete timed history", "ready"), 85],
        "mean": mean,
        "threshold": [inputs["VLV-LOCKOUT-CFM"]["object"], 85],
        "limit": [inputs["MAX-DA-T"]["object"], 85],
        "duct": [block(562, "usable discharge temp"), 85],
        "permit": [block(559, "automatic heat permitted", "permit"), 85],
        "demand": [block(562, "valid demand or zero"), 85],
        "proposed_valve": [block(562, "protected valve command", "command"), 85],
        "actual_valve": [graph["points"]["valve"], 85],
    }
    physical = {graph["points"]["valve"]}
    mode = graph.get("heat_proof")
    if mode in ("fan-status", "fan-command"):
        status = mode == "fan-status"
        source = "fan_status" if status else "fan_command"
        addr = graph["points"][source]
        label = "Fan current present" if status else "Fan output on"
        matches = inventory.get((560, label), [])
        converters = graph.get("fan_converters", [])
        if (
            graph["parallel_fan"] is not True
            or len(converters) != 2
            or len(set(converters)) != 2
            or not added.issuperset(converters)
            or len(matches) != 1
            or matches[0] not in converters
            or ("fan_status" in graph["points"]) != status
        ):
            raise ValueError("The observation does not match the selected proof signal.")
        physical.add(addr)
        control["fan_contact" if status else "fan_command"] = [addr, 85]
        control["fan_proven" if status else "fan_requested"] = [matches[0], 85]
    elif mode == "inline-unused-fan":
        if (
            graph.get("parallel_fan") is not True
            or "fan_converters" in graph
            or not {"fan_status", "fan_command"}.issubset(graph["points"])
        ):
            raise ValueError(
                "Expected the retained fan points without fan logic in the airflow interlock."
            )
    elif graph.get("parallel_fan") or "fan_converters" in graph:
        converters = graph.get("fan_converters", [])
        if (
            graph.get("parallel_fan") is not True
            or len(converters) != 6
            or len(set(converters)) != 6
            or not added.issuperset(converters)
        ):
            raise ValueError("Invalid fan conversion blocks.")
        for key, name in (("fan_command", "fan_command"), ("fan_contact", "fan_status")):
            address = graph["points"][name]
            control[key] = [address, 85]
            physical.add(address)
        for key, label in (
            ("fan_requested", "Fan requested"),
            ("fan_proven", "Fan current present"),
        ):
            matches = inventory.get((560, label), [])
            if len(matches) != 1 or matches[0] not in converters:
                raise ValueError("Invalid parallel fan conversion signal.")
            control[key] = [matches[0], 85]
    control["closing_clock"] = timer
    samples = [block(562, f"airflow second {index:02d}") for index in range(30)]
    signals_to_check = {addr for addr, pid in list(window.values()) + list(control.values())}
    if (
        physical.intersection(added)
        or not (signals_to_check - physical).issubset(added)
        or len(set(samples)) != 30
        or set(samples).intersection(signals_to_check)
        or len(signals_to_check) != len(window) + len(control) - 4
        or graph["shadow"] is not True
        or graph["old_wires_replaced"] != 0
        or graph["controls_outputs"] is not False
    ):
        raise ValueError("Grouped signals must be distinct and preserve the actual valve.")
    return {
        **({"heat_proof": mode} if mode is not None else {}),
        "window": window,
        "registers": samples,
        "control": control,
        **response_for(graph).fields(),
    }


def duration_plan(image, intent):
    """Select only timers in the receipt's reconstructed observation drawing."""
    sampling = intent["grouped_request"].get("sampling", "completed-second")
    if sampling not in ("completed-second", "guarded-second", "alternating-pulses"):
        raise ValueError("Unknown grouped sampling method for timer duration checks.")
    definitions = {
        "elapsed time clock": ("clock", 60.0),
        "even freshness timer": ("even_pulse", 5.0),
        "odd freshness timer": ("odd_pulse", 5.0),
        "complete timed history": ("history", 30.0),
    }
    if sampling == "guarded-second":
        definitions["even phase held"] = ("even_hold", 2.0)
        definitions["odd phase held"] = ("odd_hold", 2.0)
    graph = intent["compilation"]
    added = set(graph["added_objects"])
    app = MoiIdentity(image)
    found = {}
    for record in app.records:
        if record["class_id"] != 558:
            continue
        oid = app.reader.scalar(record, 75)
        if oid not in added:
            continue
        label = app.reader.scalar(record, 2390)
        if (
            not isinstance(label, str)
            or not label.startswith("Inline ")
            or label[7:] not in definitions
        ):
            raise ValueError("Unexpected timer in the grouped observation.")
        name, seconds = definitions[label[7:]]
        if name in found or app.reader.scalar(record, 3670) != 62:
            raise ValueError("Ambiguous grouped observation timer.")
        found[name] = {"object": oid, "seconds": seconds}
    if (
        len(found) != len(definitions)
        or len({v["object"] for v in found.values()}) != len(found)
        or found["clock"]["object"] != graph["runtime"]["timer"]
        or found["history"]["object"] != graph["runtime"]["ready"]
        or graph["controls_outputs"] is not False
        or graph["shadow"] is not True
    ):
        raise ValueError("Missing or mismatched grouped observation timers.")
    return found


def duration_signals(plan):
    # Separate the reads for each object. Some controllers combine adjacent
    # requests for one object. Keep a reliability check beside every value.
    return {
        f"{key}_{kind}": [timer["object"], prop]
        for kind, prop in (("configured", 1080), ("effective", 3631))
        for key, timer in plan.items()
    }


def check_durations(plan, values):
    if not isinstance(values, dict) or values.keys() != duration_signals(plan).keys():
        raise ValueError("Incomplete grouped timer duration readings.")
    for name, timer in plan.items():
        for prop in ("configured", "effective"):
            value = values[f"{name}_{prop}"]
            if type(value) is not float or value != timer["seconds"]:
                raise ValueError(
                    f"Unexpected {prop} timer duration for {name}. Expected {timer['seconds']:g} seconds, received {value!r}."
                )


async def read_durations(native, session, plan):
    values = await signals.sample(native, session, {"selectors": duration_signals(plan)})
    check_durations(plan, values)
    return values


def replay_durations(image, intent, record):
    plan = duration_plan(image, intent)
    if (
        not isinstance(record, dict)
        or set(record) != {"plan", "before", "after"}
        or record["plan"] != plan
    ):
        raise ValueError("Unexpected grouped timer duration evidence.")
    for stage in ("before", "after"):
        check_durations(plan, record[stage])


CONNECTED_POLL_SECONDS = 5.0


def same_countdown(row, *, connected):
    """A routed response can be slow even when both sampled ticks agree."""
    duration = row["received"] - row["requested"]
    return row["clock"] == row["closing_clock"] and (
        duration <= CONNECTED_POLL_SECONDS if connected else duration < 1
    )


def selected_proof(row, mode):
    if mode in ("inline-flow", "inline-unused-fan"):
        return row["ready"] and row["mean"] > row["threshold"] > 0
    actual, converted = fan_pair(mode)
    return row["ready"] and row[actual] and row[converted]


def fan_pair(mode):
    if mode == "fan-command":
        return "fan_command", "fan_requested"
    if mode == "fan-status":
        return "fan_contact", "fan_proven"
    raise ValueError("Unknown fan proof selection.")


def fan_permits(row):
    """A stopped fan can use measured primary air. A requested fan needs current."""
    active = row["fan_command"]
    return row["ready"] and (
        active == row["fan_requested"]
        and row["fan_contact"] == row["fan_proven"]
        and active == row["fan_contact"]
        and (active or row["mean"] >= row["threshold"])
    )


def fan_sample(row, fan, errors):
    if row["fan_command"] != row["fan_requested"] or row["fan_contact"] != row["fan_proven"]:
        errors["fan_conversion"] += 1
    if row["fan_command"] != row["fan_contact"]:
        fan["disagreement"] += 1
    elif row["fan_command"]:
        fan["proven_running"] += 1
    else:
        fan["idle"] += 1


class ExpectedValveSettings(StrictModel):
    """Two explicit comparison values. This model is never used to issue commands."""

    model_config = ConfigDict(frozen=True, revalidate_instances="always")
    lockout_cfm: float = Field(strict=True, gt=0)
    max_da_t_f: float = Field(strict=True, gt=0)

    @field_validator("lockout_cfm", "max_da_t_f")
    @classmethod
    def as_real(cls, value):
        # Both settings are BACnet REALs. Do not accept a tolerance band that
        # could mask a change to either setpoint during a recording.
        try:
            stored = struct.unpack(">f", struct.pack(">f", value))[0]
        except (OverflowError, struct.error) as exc:
            raise ValueError("Expected a positive finite BACnet REAL.") from exc
        if not math.isfinite(stored) or stored <= 0:
            raise ValueError("Expected a positive finite BACnet REAL.")
        return stored


def compare_control(
    rows,
    selectors,
    *,
    missed=None,
    connected=False,
    routed=False,
    response=STANDARD,
    expected_settings=None,
    heat_proof=None,
):
    """Check each stable controller observation against instantaneous protection limits."""
    lockout, limit = 30.0, 125.0
    if expected_settings is not None:
        if not connected or not isinstance(expected_settings, ExpectedValveSettings):
            raise ValueError("Expected settings require a connected valve observation.")
        settings = ExpectedValveSettings.model_validate(expected_settings)
        lockout, limit = settings.lockout_cfm, settings.max_da_t_f
    errors = Counter()
    extended = connected or routed
    stable = 0
    low = at_limit = taper = positive = unfilled = 0
    previous = None
    lower, upper = -math.inf, math.inf
    elapsed = 0
    previous_end = 0.0
    last = None
    waiting_since = None
    reset_required = False
    if len(rows) > 160:
        raise ValueError("Too many guarded-output readings.")
    gaps = reads.gaps(rows, missed, 160)
    fan = {"fan_command", "fan_contact", "fan_requested", "fan_proven"}
    if heat_proof is not None:
        expected = (
            set()
            if heat_proof in ("inline-flow", "inline-unused-fan")
            else set(fan_pair(heat_proof))
        )
        if fan.intersection(selectors) != expected:
            raise ValueError(
                "The physical and converted signals must match the selected interlock."
            )
        fan = expected
    if fan.intersection(selectors) and not fan.issubset(selectors):
        raise ValueError("A parallel fan comparison requires both fan points and both conversions.")
    parallel = bool(fan) and fan.issubset(selectors)
    feedback = {"proven_running": 0, "disagreement": 0, "idle": 0}
    for index, row in enumerate(rows):
        if set(row) != set(selectors) | {"requested", "received"}:
            raise ValueError("An observation must include every selected signal.")
        for k, v in row.items():
            if (
                k in fan
                or k in ("ready", "permit")
                or (connected and k in ("heat_enable", "flow_proof", "temperature_proof"))
            ):
                if type(v) is not bool:
                    raise ValueError("Invalid permission or history flag.")
            elif type(v) not in (int, float) or not math.isfinite(v):
                raise ValueError("Invalid numeric observation.")
        if parallel and not connected and any(row[k] for k in fan):
            errors["fan_left_idle"] += 1
        start, end = row["requested"], row["received"]
        if (
            not 0 <= previous_end <= start < end <= 125
            or (previous_end and start - previous_end > 2.5 and index not in gaps)
            or end - start > (CONNECTED_POLL_SECONDS if extended else 2.5)
        ):
            errors["observation_interruption"] += 1
        previous_end = end
        if index in gaps:
            # Demand between the two replies is unknown. Keep every measured
            # output, including all limit, opening-rate and lockout checks.
            waiting_since = None
        for value in (row["clock"], row["closing_clock"]):
            phase = registers.countdown(value)
            if previous is not None:
                elapsed += (previous - phase) % 60
            previous = phase
            lower = max(lower, start - elapsed - 1)
            upper = min(upper, end - elapsed)
        if lower >= upper:
            errors["clock_disagreement"] += 1
        paired = same_countdown(row, connected=extended)
        if (paired or expected_settings is not None) and (
            row["threshold"] != lockout or row["limit"] != limit
        ):
            errors["tuning_changed"] += 1
        if not paired:
            # A transition during transmission can conceal a recovery.
            reset_required = False
            waiting_since = None
            continue
        stable += 1
        if parallel and heat_proof:
            actual, converted = fan_pair(heat_proof)
            if row[actual] != row[converted]:
                errors["fan_conversion"] += 1
                feedback["disagreement"] += 1
            elif row[actual]:
                key = "command_on" if heat_proof == "fan-command" else "proven_running"
                feedback[key] = feedback.get(key, 0) + 1
            else:
                feedback["idle"] += 1
        elif parallel and connected:
            fan_sample(row, feedback, errors)
        valve = row["proposed_valve"]
        mean = row["mean"]
        headroom = row["limit"] - row["duct"]
        cap = response.cap(headroom)
        if (
            row["count"] != (30 if row["ready"] else 0)
            or mean < 0
            or (not row["ready"] and mean != 0)
        ):
            errors["inconsistent_history"] += 1
        if not (0 <= valve <= 100 and 0 <= row["actual_valve"] <= 100):
            errors["output_range"] += 1
        flow_ok = (
            selected_proof(row, heat_proof)
            if heat_proof
            else fan_permits(row)
            if parallel and connected
            else row["ready"] and mean >= row["threshold"]
        )
        if row["permit"] and (not flow_ok or headroom <= 0):
            errors["unsafe_permission"] += 1
        if headroom <= 0:
            reset_required = True
        elif headroom >= response.reset:
            reset_required = False
        elif reset_required and row["permit"]:
            errors["premature_recovery"] += 1
        allowed = min(max(0.0, row["demand"]), cap) if row["permit"] else 0
        if valve > allowed + 0.01:
            errors["above_allowed"] += 1
        if last:
            step = elapsed - last[0]
            if valve > last[1] + response.opening_step * step + 0.01:
                errors["opening_rate"] += 1
        # An upper bound alone would accept a frozen valve at zero. Require
        # progress under sustained permission with unsatisfied demand.
        if allowed <= valve + 0.01 or (last and valve > last[1] + 0.01):
            waiting_since = None
        elif waiting_since is None:
            waiting_since = elapsed
        elif elapsed - waiting_since >= 3:
            errors["no_response_to_demand"] += 1
        last = (elapsed, valve)
        unfilled += not row["ready"]
        low += row["ready"] and mean < row["threshold"]
        at_limit += headroom <= 0
        taper += 0 < headroom < response.band and row["demand"] > cap and row["permit"]
        positive += valve > 0.01
    enough = elapsed >= 35 and stable >= 30 and previous_end >= 35 and stable > unfilled
    return {
        "status": "mismatch" if errors else "matched" if enough else "inconclusive",
        "errors": dict(errors),
        "stable_reads": stable,
        "countdown_advance": elapsed,
        "low_flow_reads": low,
        **({"fan": feedback} if parallel and connected else {}),
        "at_limit_reads": at_limit,
        "taper_reads": taper,
        "positive_proposals": positive,
        "unfilled_reads": unfilled,
        **({"missed_polls": len(missed)} if missed else {}),
    }


def assessment(graph, compare_rows=compare_control):
    response = response_for(graph)
    if graph.get("heat_proof") is not None:
        compare_rows = partial(compare_rows, heat_proof=graph["heat_proof"])
    return compare_rows if response == STANDARD else partial(compare_rows, response=response)


def proposal_assessment(signals, timing, routed):
    """Use the valve review's tick guards on explicitly routed, timed observations."""
    if type(routed) is not bool:
        raise ValueError("Invalid routed valve observation mode.")
    assess = assessment(signals)
    if not routed:
        return assess
    if not isinstance(timing, dict) or timing.get("profile") != stamps.INDICATION:
        raise ValueError("Routed valve reads require a controller-timed airflow indication.")
    return partial(assess, routed=True)


def compare(
    signals,
    window,
    control,
    *,
    calibration=None,
    timing=None,
    device=None,
    control_misses=None,
    routed_valve_reads=False,
):
    means = (
        registers.compare("airflow-30", window, signals["window"], signals["registers"])
        if timing is None
        else stamps.compare(
            "airflow-30",
            window,
            signals["window"],
            signals["registers"],
            calibration,
            timing,
            device,
        )
    )
    if control_misses is not None and (not timing or timing.get("profile") != stamps.INDICATION):
        raise ValueError("A recovered control poll requires an airflow indication.")
    assess = proposal_assessment(signals, timing, routed_valve_reads)
    outputs = assess(control, signals["control"], missed=control_misses)
    if routed_valve_reads:
        outputs["routed_valve_reads"] = True
    states = {means["status"], outputs["status"]}
    return {
        "status": "mismatch"
        if "mismatch" in states
        else "matched"
        if states == {"matched"}
        else "inconclusive",
        "window": means,
        "proposed_output": outputs,
    }


async def identity(native, session, intent):
    expected = intent["identity"]
    device = expected["device"]
    if (await native.identity(session, device))[0] != expected:
        raise ValueError("The grouped drawing is running at a different controller.")
    await monitor.operating_state(
        native, session, expected, intent["compilation"], grouped_observation=True
    )
    stamp = await native.path._read(session, device, "last-restore-time")
    restored = getattr(stamp, "dateTime", None)
    if restored is None or restored.is_special:
        raise ValueError("A specific grouped restore time is required.")
    return str(stamp)


async def control_trace(native, session, selection, *, missed=None, assess=compare_control):
    rows = []
    start = time.monotonic()
    for i in range(160):
        requested = time.monotonic() - start
        if requested >= 105 or i + len(missed or ()) >= 160:
            break
        if missed is None:
            row = await signals.sample(native, session, {"selectors": selection})
        else:
            requested, row = await reads.poll(
                native,
                session,
                missed,
                i,
                lambda: signals.sample(native, session, {"selectors": selection}),
                lambda: time.monotonic() - start,
                deadline=105,
                limit=160,
            )
        received = time.monotonic() - start
        rows.append({"requested": requested, "received": received, **row})
        if (
            (i + 1) % 20 == 0
            and received >= 40
            and assess(rows, selection, missed=missed)["status"] != "inconclusive"
        ):
            break
        await asyncio.sleep(max(0.15, 0.65 - (received - requested)))
    return rows


async def observe(native, options):
    from .native_returned_calculation import binding

    async with native.operation(options.operation_id, "verify-grouped-observation"):
        native.available(options)
        intent, image = reviewed(native, options)
        restored = binding(native, intent, options.recovered_valve_receipt_id)
        verified_file = {"native_payload_sha256": restored["native_sha256"]} if restored else intent
        selectors = selection(image, intent["compilation"])
        timers = duration_plan(image, intent) if options.verify_timer_durations else None
        timing = stamps.prepare(options, "airflow-30")
        assess = proposal_assessment(selectors, timing, options.routed_valve_reads)
        attempt = log.begin(native.storage, intent["id"])
        lost = [] if options.airflow_indication else None
        async with native.path._path(options) as session:
            PropertyEvidence.pin(session, options.router)
            native.phase("verify-grouped-before-sampling")
            with observation.identity_budget(session, intent, options.method, missed=lost):
                restart = await identity(native, session, intent)
            native.phase("compare-running-file")
            limit = int(
                await native.path._read(session, options.device, "max-apdu-length-accepted")
            )
            if not 480 <= limit <= 65535:
                raise ValueError("Insufficient grouped read size.")

            recovery = [] if options.recover_missing_file_reply else None
            await observation.compare_file(
                native,
                session,
                verified_file,
                limit,
                recovery,
                grouped=True,
                recovery_limit=options.max_extra_file_reads,
            )
            started = utc()
            if timers:
                native.phase("check-timer-durations-before-sampling")
                initial = await read_durations(native, session, timers)
            native.phase("observe-sampling-window")
            calibration = [] if options.method in ("aligned", "controller-time") else None
            window = await observation.trace_registers(
                native,
                session,
                "airflow-30",
                selectors["window"],
                selectors["registers"],
                calibration=calibration,
                timing=timing,
            )
            native.phase("observe-proposed-valve")
            missed = [] if options.airflow_indication else None
            control = await control_trace(
                native, session, selectors["control"], missed=missed, assess=assess
            )
            if timers:
                native.phase("check-timer-durations-after-sampling")
                final = await read_durations(native, session, timers)
            finished = utc()
            if options.include_network_inputs:
                native.phase("check-grouped-network-inputs")
                inputs = await handoff.observe_grouped_inputs(
                    native, session, intent, "grouped_request"
                )
            native.phase("compare-grouped-after-sampling")
            await observation.compare_file(
                native,
                session,
                verified_file,
                limit,
                recovery,
                grouped=True,
                recovery_limit=options.max_extra_file_reads,
            )
            native.phase("verify-grouped-after-sampling")
            with observation.identity_budget(session, intent, options.method, missed=lost):
                if (
                    await identity(native, session, intent) != restart
                    or reviewed(native, options)[0] != intent
                    or binding(native, intent, options.recovered_valve_receipt_id) != restored
                ):
                    raise ValueError("The original station, receipt or startup time changed.")
            native.path._guard(session)
        evidence = {
            "profile": PROFILE,
            "receipt_id": intent["id"],
            "identity": intent["identity"],
            "target": intent["target"],
            "native_sha256": verified_file["native_payload_sha256"],
            **({"returned_calculation": restored} if restored else {}),
            "last_restore_time": restart,
            "read_only": True,
            "controls_outputs": False,
            "authorizes_transfer": False,
            "selectors": selectors,
            "started_at": started,
            "finished_at": finished,
            "window": window,
            "control": control,
            "comparison": compare(
                selectors,
                window,
                control,
                calibration=calibration,
                timing=timing,
                device=options.device,
                control_misses=missed,
                routed_valve_reads=options.routed_valve_reads,
            ),
        }
        if options.routed_valve_reads:
            evidence["routed_valve_reads"] = True
        if options.include_network_inputs:
            evidence["network_inputs"] = inputs
        if missed:
            evidence["missed_control_polls"] = missed
        if timers:
            evidence["timer_durations"] = {"plan": timers, "before": initial, "after": final}
        if calibration is not None:
            evidence["clock_alignment"] = calibration
        if timing is not None:
            evidence["controller_time"] = timing
        if recovery is not None:
            evidence["file_read_recovery"] = recovery
            if options.max_extra_file_reads > 1:
                evidence["max_extra_file_reads"] = options.max_extra_file_reads
        if lost:
            evidence["missed_identity_reads"] = lost
        proof = {**evidence, "evidence_sha256": seal(evidence)}
        log.finish(native.storage, attempt, proof)
        return proof


def latest(native, intent, image, *, recovered_valve_receipt_id=None):
    from .native_returned_calculation import binding

    with native.storage.store.connect() as db:
        row = log._latest(db, intent["id"])
    if not row or not row[1]:
        raise ValueError("Complete the latest grouped observation before using its result.")
    wrapper = checked(row[1])
    proof = wrapper["window"]
    started = datetime.fromisoformat(proof["started_at"])
    finished = datetime.fromisoformat(proof["finished_at"])
    now = datetime.now(UTC)
    returned = binding(native, intent, recovered_valve_receipt_id)
    if proof.get("returned_calculation") != returned or (
        returned and started <= datetime.fromisoformat(returned["confirmed_at"])
    ):
        raise ValueError("The latest observation must follow this exact original return.")
    selectors = selection(image, intent["compilation"])
    if "timer_durations" in proof:
        replay_durations(image, intent, proof["timer_durations"])
    if (
        wrapper["sequence"] != row[0]
        or wrapper["receipt_id"] != intent["id"]
        or proof["profile"] != PROFILE
        or proof["receipt_id"] != intent["id"]
        or not now - timedelta(hours=24)
        <= started
        < finished
        <= datetime.fromisoformat(wrapper["collected_at"])
        <= now
        or proof["identity"] != intent["identity"]
        or proof["target"] != intent["target"]
        or proof["native_sha256"]
        != (returned["native_sha256"] if returned else intent["native_payload_sha256"])
        or proof["read_only"] is not True
        or proof["controls_outputs"] is not False
        or proof["authorizes_transfer"] is not False
        or ("routed_valve_reads" in proof and proof["routed_valve_reads"] is not True)
        or not proof["last_restore_time"]
        or proof["selectors"] != selectors
        or proof["comparison"]["status"] != "matched"
        or proof["evidence_sha256"]
        != seal({k: v for k, v in proof.items() if k != "evidence_sha256"})
        or ("controller_time" in proof and not isinstance(proof["controller_time"], dict))
        or compare(
            selectors,
            proof["window"],
            proof["control"],
            calibration=proof.get("clock_alignment"),
            timing=proof.get("controller_time"),
            device=intent["identity"]["device"],
            control_misses=proof.get("missed_control_polls"),
            routed_valve_reads=proof.get("routed_valve_reads", False),
        )
        != proof["comparison"]
    ):
        raise ValueError("The latest grouped observation is incomplete, inconsistent or expired.")
    if "clock_alignment" in proof and "controller_time" not in proof:
        cadence.validate(proof["clock_alignment"], proof["window"])
    if intent.get("grouped_request", {}).get("combined_observation"):
        from .native_combined_observation import require_measurements

        require_measurements(proof)
    return proof
