"""Bounded discharge limit curves shared by the drawing and its independent readback."""

import struct
from dataclasses import dataclass


@dataclass(frozen=True)
class DischargeResponse:
    band: int
    opening_step: float
    reset: int

    @property
    def gain(self):
        # The multiplier lives in one native REAL input. Compare the exact
        # encoded value, including its single-precision rounding.
        return struct.unpack(">f", struct.pack(">f", 100.0 / self.band))[0]

    def cap(self, headroom):
        return max(0.0, min(100.0, self.gain * headroom))

    def fields(self):
        # Existing drawings and sealed receipts must remain byte-for-byte unchanged.
        if self == STANDARD:
            return {}
        if self not in (EARLY, LOW_GAIN):
            raise ValueError("Unsupported valve response.")
        return {
            "discharge_response": {
                "profile": "low-gain/1" if self == LOW_GAIN else "early-taper/1",
                "throttle_band_f": self.band,
                "max_opening_per_tick_pct": self.opening_step,
                "reset_margin_f": self.reset,
            }
        }


STANDARD = DischargeResponse(10, 5.0, 2)
EARLY = DischargeResponse(40, 0.125, 5)
LOW_GAIN = DischargeResponse(125, 0.125, 5)


def choice(early_taper=False, low_gain=False):
    if type(early_taper) is not bool or type(low_gain) is not bool or (early_taper and low_gain):
        raise ValueError("Choose only one heating valve response.")
    return LOW_GAIN if low_gain else EARLY if early_taper else STANDARD


def selected(options):
    return choice(getattr(options, "early_taper", False), getattr(options, "low_gain", False))


def response_for(graph):
    """Accept only compiled profiles, never client-supplied gains or timing constants."""
    if "discharge_response" not in graph:
        return STANDARD
    for item in (EARLY, LOW_GAIN):
        if graph["discharge_response"] == item.fields()["discharge_response"]:
            return item
    raise ValueError("Unknown or changed discharge response in the reviewed drawing.")
