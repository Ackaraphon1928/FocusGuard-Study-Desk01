"""Reserved for additional local desk detectors.

The camera worker already supplies phone-in-hand evidence before a crop is made.
Other checks currently fall through to tier 3.
"""

from __future__ import annotations

from parentsense_contracts.activity import Verdict

from .scheduler import CheckRequest

__all__ = ["decide"]


def decide(crop: bytes, req: CheckRequest) -> Verdict | None:
    return None
