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
        or check["comparison"]["status"] != "matched"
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
