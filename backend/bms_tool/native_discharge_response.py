"""Bounded discharge limit curves shared by the drawing and its independent readback."""

from dataclasses import dataclass


@dataclass(frozen=True)
class DischargeResponse:
    band: int
    opening_step: float
    reset: int

    def cap(self, headroom):
        return max(0.0, min(100.0, (100.0 / self.band) * headroom))

    def fields(self):
        # Existing drawings and sealed receipts must remain byte-for-byte unchanged.
        if self == STANDARD:
            return {}
        return {
            "discharge_response": {
                "profile": "early-taper/1",
                "throttle_band_f": self.band,
                "max_opening_per_tick_pct": self.opening_step,
                "reset_margin_f": self.reset,
            }
        }


STANDARD = DischargeResponse(10, 5.0, 2)
EARLY = DischargeResponse(40, 0.125, 5)


def response_for(graph):
    """Accept only compiled profiles, never client-supplied gains or timing constants."""
    if "discharge_response" not in graph:
        return STANDARD
    if graph["discharge_response"] != EARLY.fields()["discharge_response"]:
        raise ValueError("Unknown or changed discharge response in the reviewed drawing.")
    return EARLY
