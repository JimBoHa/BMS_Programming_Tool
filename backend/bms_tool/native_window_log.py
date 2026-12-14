"""Keep service-collected observations separate from the immutable transfer receipt."""

from datetime import UTC, datetime, timedelta

from . import native_window_cadence as cadence
from . import native_window_registers as retained
from . import native_window_stamps as stamps
from .application_store import PROFILE, checked, encoded, evidence, identifier, utc
from .moi_identity import seal
from .native_window_evidence import compare_trace


def _latest(db, receipt):
    return db.execute(
        "SELECT sequence,body FROM application_window_observations "
        "WHERE receipt_id=? ORDER BY sequence DESC LIMIT 1",
        (identifier(receipt),),
    ).fetchone()


def begin(storage, receipt):
    """A lost connection must not leave an older passing run as the current one."""
    with storage.store.connect() as db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT pending,intent FROM application_transfers WHERE id=?",
            (identifier(receipt),),
        ).fetchone()
        if not row or row[0] or checked(row[1])["id"] != receipt:
            raise ValueError("Select a completed transfer before observing the window.")
        if db.execute("SELECT COUNT(*) FROM application_window_observations").fetchone()[0] >= 2048:
            raise ValueError("The observation journal is full.")
        return db.execute(
            "INSERT INTO application_window_observations(receipt_id,started,body) VALUES(?,?,NULL)",
            (receipt, utc()),
        ).lastrowid


def finish(storage, attempt, proof):
    receipt = identifier(proof["receipt_id"])
    raw = encoded(
        evidence(
            {
                "profile": PROFILE,
                "sequence": attempt,
                "receipt_id": receipt,
                "collected_at": utc(),
                "window": proof,
            }
        )
    )
    checked(raw)
    with storage.store.connect() as db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        row = _latest(db, receipt)
        if not row or row[0] != attempt or row[1] is not None:
            raise ValueError("This observation is no longer the latest open attempt.")
        db.execute(
            "UPDATE application_window_observations SET body=? "
            "WHERE sequence=? AND receipt_id=? AND body IS NULL",
            (raw, attempt, receipt),
        )


def latest(storage, intent, selectors):
    """Only the service can create a qualification record. Never import a client trace."""
    with storage.store.connect() as db:
        row = _latest(db, intent["id"])
    return _validate(row, intent, selectors, status="matched")


def _validate(row, intent, selectors, *, status):
    if not row or not row[1]:
        raise ValueError("Run a complete observation of the installed sampling monitor.")
    wrapper = checked(row[1])
    check = wrapper["window"]
    mode = intent["compilation"]["window_probe"]["mode"]
    digest = seal({k: v for k, v in check.items() if k != "evidence_sha256"})
    now = datetime.now(UTC)
    start = datetime.fromisoformat(check["started_at"])
    end = datetime.fromisoformat(check["finished_at"])
    if (
        wrapper["sequence"] != row[0]
        or not now - timedelta(hours=24)
        <= start
        < end
        <= datetime.fromisoformat(wrapper["collected_at"])
        <= now
        or wrapper["receipt_id"] != intent["id"]
        or check["receipt_id"] != intent["id"]
        or check["profile"] not in ("native-completed-second-readback/1", retained.PROFILE)
        or check["identity"] != intent["identity"]
        or check["target"] != intent["target"]
        or check["evidence_sha256"] != digest
        or check["native_sha256"] != intent["native_payload_sha256"]
        or check["read_only"] is not True
        or check["authorizes_transfer"] is not False
        or not check["last_restore_time"]
        or check["selectors"] != selectors
        or check["comparison"]["status"] != status
    ):
        raise ValueError("The latest sampling evidence is expired, inconsistent or inconclusive.")
    if check["profile"] == retained.PROFILE:
        registers = retained.slots(intent["compilation"])
        if check.get("registers") != registers:
            raise ValueError("The retained register addresses have changed.")
        if "controller_time" in check:
            computed = stamps.compare(
                mode,
                check["observations"],
                selectors,
                registers,
                check.get("clock_alignment"),
                check["controller_time"],
                intent["identity"]["device"],
            )
        else:
            if "clock_alignment" in check:
                cadence.validate(check["clock_alignment"], check["observations"])
            computed = retained.compare(mode, check["observations"], selectors, registers)
    else:
        if "controller_time" in check:
            raise ValueError("Device time requires retained-register observations.")
        computed = compare_trace(mode, check["observations"])
    if computed != check["comparison"]:
        raise ValueError("The latest sampling evidence is inconsistent with the measured values.")
    return check


def paired_clock(storage, intent, selectors):
    """Reopen the last two clock runs without altering either observation."""
    if intent["compilation"]["window_probe"]["mode"] != "clock-30":
        raise ValueError("Only the deterministic clock diagnostic supports paired observations.")
    with storage.store.connect() as db:
        rows = db.execute(
            "SELECT sequence,body FROM application_window_observations "
            "WHERE receipt_id=? ORDER BY sequence DESC LIMIT 2",
            (identifier(intent["id"]),),
        ).fetchall()
    if len(rows) != 2:
        raise ValueError("Two consecutive clock observations are required.")

    runs = [_validate(row, intent, selectors, status="inconclusive") for row in reversed(rows)]
    first, last = runs
    if (
        first["last_restore_time"] != last["last_restore_time"]
        or datetime.fromisoformat(first["finished_at"])
        >= datetime.fromisoformat(last["started_at"])
        or first["evidence_sha256"] == last["evidence_sha256"]
    ):
        raise ValueError("Clock runs must be separate and on the same restart.")
    comparison = _coverage(runs)
    return evidence(
        {
            "profile": "native-paired-clock-coverage/1",
            "receipt_id": intent["id"],
            "target": intent["target"],
            "identity": intent["identity"],
            "native_sha256": intent["native_payload_sha256"],
            "started_at": first["started_at"],
            "finished_at": last["finished_at"],
            "last_restore_time": last["last_restore_time"],
            "read_only": True,
            "authorizes_transfer": False,
            "observations_sha256": [run["evidence_sha256"] for run in runs],
            "comparison": comparison,
        }
    )


def _coverage(runs):
    phases = set()
    counts = []
    rollovers = repeats = comparisons = 0
    for run in runs:
        timing = run.get("controller_time") or {}
        result = run["comparison"]
        standard = result.get("standard_replay", {})
        if (
            timing.get("profile") != stamps.CLOCK_SETTLING
            or result["errors"]
            or standard.get("errors") != {}
            or result["early_previous_mean_reads"]
            or result["countdown_advance"] < 60
            or result["compared_means"] < 30
            or result["register_positions"] != 30
            or result["cross_checks"] < 30
        ):
            raise ValueError("Each clock run needs consistent settled means and all registers.")
        # Replay timing separately. Never compare separated runs as adjacent
        # seconds, and never choose a sample based on the value it returned.
        rows, alignment = run["observations"], run["clock_alignment"]
        gaps = cadence.validate(
            alignment,
            rows,
            missed=timing.get("missed_polls"),
            controller_time=True,
            bounded_countdown=True,
        )
        clock = stamps.Clock(indication=True)
        covered = set()
        for index, (row, bounds) in enumerate(zip(alignment + rows, timing["bounds"], strict=True)):
            valid = clock.add(
                row, bounds, calibration=index < len(alignment), recovered=index in gaps
            )
            if valid and clock.stable(row, stamps.LATE):
                covered.add(retained.countdown(row["clock"]))
        if len(covered) != result["clock_positions"]:
            raise ValueError("Inconsistent settled clock positions.")
        phases.update(covered)
        counts.append(len(covered))
        # Both passes have veto power. The rollover must be observed directly
        # within a standard replay, and the repeat within a settled replay.
        rollovers += standard["rollovers"]
        repeats += result["same_second_pairs"]
        comparisons += result["compared_means"]
    if len(phases) != 60 or not rollovers or not repeats:
        raise ValueError("Clock coverage still lacks a position, rollover or repeated reading.")
    return {
        "mode": "clock-30",
        "status": "matched",
        "errors": {},
        "clock_positions": len(phases),
        "settled_positions_by_run": counts,
        "standard_rollovers": rollovers,
        "same_second_pairs": repeats,
        "compared_means": comparisons,
        "controls_outputs": False,
        "physical_operation_verified": False,
    }
