"""Measure timing and airflow together on a calculation with no output connections."""

from . import native_inline_sampling_proof as sampling
from . import native_snapshot_restore as restore
from .native_window_stamps import INDICATION

PROFILE = "native-combined-calculation/1"


def validate(options):
    if not options.combined_observation:
        if not options.clock_receipt or not options.flow_receipt:
            raise ValueError("Select both clock and airflow receipts or a combined observation.")
        return
    if (
        options.sampling != "alternating-pulses"
        or options.combine_clock_observations
        or any(
            x is not None
            for x in (
                options.clock_receipt,
                options.flow_receipt,
                options.prior_observation_receipt,
                options.prior_return_receipt,
            )
        )
    ):
        raise ValueError(
            "A combined observation requires alternating pulses and no prior trial selections."
        )


def combined(options):
    # The standalone layout checker also accepts drawing-only option sets.
    if getattr(options, "combined_observation", False) is False:
        return False
    if options.combined_observation is not True:
        raise ValueError("Select a combined observation explicitly.")
    validate(options)
    return True


def plan(options, identity, files):
    """Bind the measurement plan to this source. This records no successful trial."""
    if not combined(options) or options.device != identity["device"]:
        raise ValueError("The combined measurement plan requires the selected controller.")
    return {
        "profile": PROFILE,
        "status": "awaiting-live-measurement",
        "original_shape": sampling.application_shape(restore.merged(files)[1]),
        "device": identity["device"],
        "capture_id": options.capture_id,
        "snapshot_sha256": options.snapshot_sha256,
        "draft_review_sha256": options.draft_review_sha256,
        "parallel_fan": options.parallel_fan,
        "controls_outputs": False,
    }


def require_measurements(trace):
    """Use only after re-deriving this controller's measurements from its raw samples."""
    timing = trace.get("controller_time") or {}
    result = trace["comparison"]
    window = result["window"]
    indication = window.get("airflow_indication") or {}
    valve = result["proposed_output"]
    if (
        not trace.get("timer_durations")
        or not trace.get("clock_alignment")
        or timing.get("profile") != INDICATION
        or timing.get("register_layout") != "centered"
        or result.get("status") != "matched"
        or window.get("status") != "matched"
        or window.get("mode") != "airflow-30"
        or window.get("time_source") != INDICATION
        or window.get("register_positions") != 30
        or window.get("observed_seconds", 0) < 30
        or window.get("countdown_advance", 0) < 60
        or window.get("max_countdown_difference_hundredths", 501) > 500
        or indication.get("comparisons", 0) < 30
        or indication.get("agreement", 0) < 0.9
        or window.get("errors") != {}
        or valve.get("status") != "matched"
        or valve.get("stable_reads", 0) < 30
    ):
        raise ValueError(
            "Complete the combined timer, controller clock, airflow and proposed valve measurements on this controller."
        )
