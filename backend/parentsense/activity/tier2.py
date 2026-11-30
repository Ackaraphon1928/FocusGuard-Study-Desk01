"""Reserved for local desk detectors that may decide a check alone (spec v3 5.3).

Nothing may yet: tier-2 rules must be calibrated first (spec 5.3, E2). The camera's phone-in-hand
signal is only a hint that opens a check (``ActivityService.tick``); every check falls through to tier 3.
"""

from __future__ import annotations

from parentsense_contracts.activity import Verdict

from .scheduler import CheckRequest

__all__ = ["decide"]


def decide(crop: bytes, req: CheckRequest) -> Verdict | None:
    return None
