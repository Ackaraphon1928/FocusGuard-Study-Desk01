"""The enforcement alert (spec v3 section 5.6): two agreeing off-task verdicts, then the buzzer.

One bad frame never alerts: the alert needs two tier-3 verdicts with the same off-task label, 20 to
120 s apart, with no different verdict between them, an ACTIVE assignment, the guardian's
``enforcement_buzzer`` rule on, and 300 s since the last alert. The policy holds no clock and no image.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import datetime
from typing import Final

from parentsense_contracts.activity import ActivityLabel, Verdict
from parentsense_contracts.family import FamilyRules

from .constants import ENFORCEMENT_COOLDOWN_SECONDS, ENFORCEMENT_GAP_SECONDS, TIER3_CONFIDENCE

__all__ = ["EnforcementPolicy", "MESSAGES"]

MESSAGES: Final = {
    ActivityLabel.PHONE_IN_USE: "Phone away, back to the worksheet.",
    ActivityLabel.HEAD_DOWN: "Head up, back to work.",
}


class EnforcementPolicy:
    def __init__(
        self, *, rules: Callable[[], FamilyRules | None], active: Callable[[], bool],
        emit: Callable[[str, datetime], None],
    ) -> None:
        """``emit(message, now)`` stores the alert event and sounds the buzzer."""
        self._rules = rules
        self._active = active
        self._emit = emit
        self._lock = threading.Lock()
        self._first: Verdict | None = None
        self._last_alert: datetime | None = None

    def observe(self, v: Verdict, now: datetime) -> bool:
        """Take one verdict, received at ``now``; true when an alert was emitted."""
        with self._lock:
            if v.label not in MESSAGES or v.tier != 3 or v.confidence < TIER3_CONFIDENCE:
                self._first = None  # anything else between two verdicts breaks the pair
                return False
            first = self._first
            if first is None or first.label is not v.label:
                self._first = v
                return False
            gap = (v.captured_at - first.captured_at).total_seconds()
            low, high = ENFORCEMENT_GAP_SECONDS
            if gap < low:
                return False  # too close: it is the same moment, not a second look
            if gap > high:
                self._first = v
                return False
            self._first = None
            rules = self._rules()
            if rules is None or not rules.enforcement_buzzer or not self._active():
                return False
            if (self._last_alert is not None
                    and (now - self._last_alert).total_seconds() < ENFORCEMENT_COOLDOWN_SECONDS):
                return False
            self._last_alert = now
        self._emit(MESSAGES[v.label], now)
        return True
