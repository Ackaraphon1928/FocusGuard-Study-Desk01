"""Tier 2, the on-device desk detector, is Later (spec v3 section 13.1).

Its slot in the cascade (spec 5.6) is this function: it never decides, so every check that reaches it
escalates to tier 3 (or becomes UNCLEAR without ai_images or budget). A real detector replaces the
body and returns a tier-2 verdict only for the cases spec 5.3 allows.
"""

from __future__ import annotations

from parentsense_contracts.activity import Verdict

from .scheduler import CheckRequest

__all__ = ["decide"]


def decide(crop: bytes, req: CheckRequest) -> Verdict | None:
    return None
