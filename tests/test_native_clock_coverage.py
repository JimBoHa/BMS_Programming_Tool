"""Clock coverage can only use consecutive service observations of one restart."""

from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address
from socket import INADDR_LOOPBACK

import pytest
from bms_tool import native_inline_grouped as grouped
from bms_tool import native_window_log as history
from bms_tool import native_window_registers as retained
from bms_tool.application_store import ApplicationStore, evidence
from bms_tool.storage import Store

from .test_native_window_stamps import DEVICE, centered_capture, timing


def example(part, *, missing, repeated=True, damage=False):
    args = centered_capture("clock-30")
    _, rows, selectors, cells, alignment, clock, _ = args
    clock["profile"] = timing.CLOCK_SETTLING
    for index, row in enumerate(rows):
        tick, later = divmod(index, 2)
        if tick % 60 == missing:
            delay = 11 if not later else 31
        elif tick == 7 and repeated:
            delay = 63 if not later else 84
        else:
            continue
        stamp = tick * 100 + delay
        row["requested"] = len(alignment) + stamp / 100 - 0.05
        row["received"] = row["requested"] + 0.1
        clock["bounds"][len(alignment) + index] = [stamp, stamp + 1]
    if damage:
        rows[15]["mean"] += 2
    end = datetime.now(UTC) - timedelta(minutes=10 - 4 * part)
    return {
        "profile": retained.PROFILE,
        "selectors": selectors,
        "observations": rows,
        "clock_alignment": alignment,
        "controller_time": clock,
        "registers": cells,
        "comparison": timing.compare(*args),
        "started_at": (end - timedelta(seconds=155)).isoformat(),
        "finished_at": end.isoformat(),
    }


@pytest.fixture
def store_fixture(tmp_path):
    store = ApplicationStore(Store(tmp_path))
    cells = centered_capture("clock-30")[3]
    probe = dict(mode="clock-30", samples=cells)
    probe.update(
        {name: name for name in ("phase", "odd", "even_track", "odd_track", "sample", "mean")}
    )
    rid = "4" * 32
    target = {"address": str(IPv4Address(INADDR_LOOPBACK)), "router": None, "dnet": None}
    intent = store.intent(
        {
            "id": rid,
            "identity": {"device": DEVICE},
            "target": target,
            "native_payload_sha256": "3" * 64,
            "compilation": dict(window_probe=probe, added_objects=cells, clock_witness="clock"),
        }
    )
    store.finish(rid, {"intent_sha256": intent["evidence_sha256"], "status": "verified"})
    return store, intent


def two_runs(link, fault=None):
    store, intent = link
    template = dict(
        receipt_id=intent["id"],
        identity=intent["identity"],
        target=intent["target"],
        native_sha256=intent["native_payload_sha256"],
        read_only=True,
        authorizes_transfer=False,
        last_restore_time="controller-restart",
    )
    items = []
    for part in range(2):
        data = example(
            part,
            missing=12 if not part or fault == "gap" else 22,
            repeated=fault != "repeat",
            damage=(fault == "mean" and not part),
        )
        if part == 1 and fault == "restart":
            data["last_restore_time"] = "second-restart"
        if part == 1 and fault == "overlap":
            data["started_at"] = items[0]["started_at"]
        if part == 0 and fault == "tamper":
            data["observations"][15]["mean"] += 1
        if part == 0 and fault == "other-image":
            data["native_sha256"] = "5" * 64
        if part == 0 and fault == "stale":
            data["started_at"] = (datetime.now(UTC) - timedelta(hours=25)).isoformat()
        item = evidence({**template, **data})
        items.append(item)
        if part == 1 and fault == "one":
            continue
        if part == 1 and fault == "interrupted":
            history.begin(store, intent["id"])
        history.finish(store, history.begin(store, intent["id"]), item)
    return store, intent, data["selectors"], items


def test_complementary_coverage_is_replayable_without_rewriting_the_journal(
    tmp_path, store_fixture
):
    store, intent, selectors, runs = two_runs(store_fixture)
    assert [x["comparison"]["clock_positions"] for x in runs] == [59, 59]
    before = store.receipt(intent["id"])
    with pytest.raises(ValueError, match="inconclusive"):
        history.latest(store, intent, selectors)
    result = history.paired_clock(store, intent, selectors)
    assert result["observations_sha256"] == [x["evidence_sha256"] for x in runs]
    assert result["comparison"]["clock_positions"] == 60
    assert result["comparison"]["standard_rollovers"] > 0
    assert result["comparison"]["same_second_pairs"] > 0
    assert result["read_only"] and not result["authorizes_transfer"]
    reopened = ApplicationStore(Store(tmp_path))
    assert history.paired_clock(reopened, intent, selectors) == result
    assert reopened.receipt(intent["id"]) == before
    history.begin(reopened, intent["id"])
    with pytest.raises(ValueError, match="complete observation"):
        history.paired_clock(reopened, intent, selectors)


@pytest.mark.parametrize(
    "fault",
    [
        "one",
        "interrupted",
        "gap",
        "restart",
        "mean",
        "tamper",
        "other-image",
        "overlap",
        "stale",
        "repeat",
        "airflow",
        "selector",
    ],
)
def test_no_clock_credit_for_incomplete_or_conflicting_sources(store_fixture, fault):
    store, intent, selectors, _ = two_runs(store_fixture, fault)
    if fault == "airflow":
        intent["compilation"]["window_probe"]["mode"] = "airflow-30"
    if fault == "selector":
        selectors["mean"] = ["changed", 85]
    with pytest.raises(ValueError):
        history.paired_clock(store, intent, selectors)


def test_joint_coverage_is_opt_in_and_review_bound():
    fields = grouped.GroupedReview.model_fields
    assert fields["combine_clock_observations"].default is False
    for value in (None, "true", 1):
        with pytest.raises(ValueError, match="combine_clock_observations"):
            grouped.GroupedReview.model_validate({"combine_clock_observations": value})
    ordinary = grouped.GroupedReview.model_construct()
    assert "combine_clock_observations" not in grouped.receipt_fields(ordinary)["grouped_request"]
    requested = ordinary.model_copy(update={"combine_clock_observations": True})
    assert (
        grouped.receipt_fields(requested)["grouped_request"]["combine_clock_observations"] is True
    )
