"""Only completed server observations can support a later diagnostic review."""

from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address
from socket import INADDR_LOOPBACK

import pytest
from bms_tool import native_window_log as history
from bms_tool.application_store import ApplicationStore, utc
from bms_tool.moi_identity import seal
from bms_tool.native_window_evidence import compare_trace
from bms_tool.storage import Store

from .test_native_window_evidence import series


@pytest.fixture
def retained(tmp_path):
    store = ApplicationStore(Store(tmp_path))
    rid = "4" * 32
    target = {"address": str(IPv4Address(INADDR_LOOPBACK)), "router": None, "dnet": None}
    intent = store.intent(
        {
            "target": target,
            "id": rid,
            "identity": {"device": "device,41"},
            "native_payload_sha256": "3" * 64,
            "compilation": {"window_probe": {"mode": "clock-30"}},
        }
    )
    with pytest.raises(ValueError, match="completed transfer"):
        history.begin(store, rid)
    store.finish(rid, {"intent_sha256": intent["evidence_sha256"], "status": "verified"})
    readings = series("clock-30", seconds=77)
    values = {
        "profile": "native-completed-second-readback/1",
        "receipt_id": rid,
        "target": target,
        "identity": intent["identity"],
        "native_sha256": intent["native_payload_sha256"],
        "started_at": (datetime.now(UTC) - timedelta(seconds=80)).isoformat(),
        "finished_at": utc(),
        "last_restore_time": "controller-restart",
        "read_only": True,
        "selectors": {"phase": ["analog-value,2", 85]},
        "observations": readings,
        "comparison": compare_trace("clock-30", readings),
        "authorizes_transfer": False,
    }
    return store, intent, {**values, "evidence_sha256": seal(values)}


def test_comparison_persists_across_processes_without_changing_transfer(tmp_path, retained):
    store, intent, proof = retained
    rid = intent["id"]
    original = store.receipt(rid)
    with pytest.raises(ValueError, match="complete observation"):
        history.latest(store, intent, proof["selectors"])
    attempt = history.begin(store, rid)
    history.finish(store, attempt, proof)
    reopened = ApplicationStore(Store(tmp_path))
    assert history.latest(reopened, intent, proof["selectors"]) == proof
    assert reopened.receipt(rid) == original
    with pytest.raises(ValueError, match="open attempt"):
        history.finish(store, attempt, proof)
    history.begin(reopened, rid)
    with pytest.raises(ValueError, match="complete observation"):
        history.latest(store, intent, proof["selectors"])


def test_cannot_finish_a_superseded_observation(retained):
    store, intent, proof = retained
    first = history.begin(store, intent["id"])
    second = history.begin(store, intent["id"])
    with pytest.raises(ValueError, match="open attempt"):
        history.finish(store, first, proof)
    history.finish(store, second, proof)
    assert history.latest(store, intent, proof["selectors"]) == proof


@pytest.mark.parametrize("change", ["replay", "trace", "elapsed", "passed", "writes", "digest"])
def test_current_evidence_rechecks_source_age_integrity_and_arithmetic(retained, change):
    store, intent, proof = retained
    check = history.begin(store, intent["id"])
    proof.pop("evidence_sha256")
    if change == "replay":
        proof["identity"] = {"device": "device,300"}
    elif change == "trace":
        proof["observations"][44]["mean"] += 5
    elif change == "elapsed":
        proof["started_at"] = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    elif change == "passed":
        proof["comparison"]["status"] = "inconclusive"
    elif change == "writes":
        proof["authorizes_transfer"] = True
    proof["evidence_sha256"] = "0" * 64 if change == "digest" else seal(proof)
    history.finish(store, check, proof)
    with pytest.raises(ValueError, match="inconsistent"):
        history.latest(store, intent, proof["selectors"])
