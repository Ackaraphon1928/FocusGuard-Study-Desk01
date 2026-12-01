"""When a check opens (spec v3 section 5.2): T1 lean, T4 spot check, T5 on demand, T6 confirmation.

The scheduler holds no lock and never reads the clock: its caller passes ``now`` (the runtime tick
once per second) and the seeded random generator. At most one check is open at a time. T2 (hands
up) and T3 (restless and noisy) are Later; they need the tier-2 detector and keypoints.
"""

from __future__ import annotations

import random
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from parentsense_contracts.activity import CheckTrigger
from parentsense_contracts.family import SPOT_CHECK_MEAN_SECONDS, FamilyRules, SpotChecks

from .constants import (
    LOCAL_HINT_COOLDOWN_SECONDS,
    T1_COOLDOWN_SECONDS,
    T1_LEAN_SECONDS,
    T4_INITIAL_DELAY_SECONDS,
    T4_MAX_INTERVAL_SECONDS,
    T5_MIN_INTERVAL_SECONDS,
    T6_DELAY_SECONDS,
)

__all__ = ["CheckBusy", "CheckRateLimited", "CheckRequest", "CheckScheduler", "ChecksOff"]


class CheckBusy(Exception):
    """A check is already open."""


class CheckRateLimited(Exception):
    """The student asked for a check less than a minute after the last one."""


class ChecksOff(Exception):
    """The family rules keep desk images off, so no check opens."""


@dataclass(frozen=True)
class CheckRequest:
    check_id: str
    trigger: CheckTrigger
    due_at: datetime
    cmd_id: str | None = None  # set for a guardian's Peek


def _seconds(value: float) -> timedelta:
    return timedelta(seconds=value)


class CheckScheduler:
    def __init__(self, *, rules: Callable[[], FamilyRules | None], rng: random.Random) -> None:
        self._mutex = threading.RLock()
        self._rules = rules
        self._rng = rng
        self._open: str | None = None
        self._next_t4: datetime | None = None
        self._first_t4_done: bool = False
        self._t6_at: datetime | None = None
        self._lean_since: datetime | None = None
        self._last_t1: datetime | None = None
        self._last_hint: datetime | None = None
        self._last_student_t5: datetime | None = None

    # -- state ------------------------------------------------------------------------------

    @property
    def open_check(self) -> str | None:
        with self._mutex:
            return self._open

    def _images_allowed(self) -> bool:
        """With no family rules yet (an unpaired desk) the contract default, images on, applies."""
        rules = self._rules()
        return rules is None or rules.ai_images

    def _spot_checks(self) -> SpotChecks:
        rules = self._rules()
        return SpotChecks.normal if rules is None else rules.spot_checks

    def _open_request(self, trigger: CheckTrigger, now: datetime, cmd_id: str | None = None) -> CheckRequest:
        check_id = f"c-{self._rng.getrandbits(48):012x}"
        self._open = check_id
        return CheckRequest(check_id, trigger, now, cmd_id)

    def _draw_t4(self, now: datetime) -> datetime | None:
        spot = self._spot_checks()
        if spot is SpotChecks.off:
            return None
        wait = min(self._rng.expovariate(1.0 / SPOT_CHECK_MEAN_SECONDS[spot]), T4_MAX_INTERVAL_SECONDS)
        return now + _seconds(wait)

    # -- the tick ---------------------------------------------------------------------------

    def tick(
        self, now: datetime, gate_open: bool, posture: str, assignment_active: bool, phone_hint: bool = False,
    ) -> CheckRequest | None:
        with self._mutex:
            return self._tick(now, gate_open, posture, assignment_active, phone_hint)

    def _tick(
        self, now: datetime, gate_open: bool, posture: str, assignment_active: bool, phone_hint: bool = False,
    ) -> CheckRequest | None:
        """Called once per second; returns the check to open now, if any.

        ``phone_hint``: the local detector sees a phone in hand (spec v3 5.1: tier 1 decides *whether* to
        look closer). It opens a check, labelled T1 because the contract has no trigger of its own, at
        most once per ``LOCAL_HINT_COOLDOWN_SECONDS``. The hint is not a verdict: the cloud decides.

        ``gate_open`` is the caller's gate (present, tracker settled or tracking off); a check opens
        only in an ACTIVE assignment and only while the family rules allow desk images.
        """
        if not assignment_active:
            self._first_t4_done = False
            self._lean_since = None
            self._t6_at = None
            self._next_t4 = None
            return None
        if not (gate_open and self._images_allowed()):
            # Timers describe time at the desk: closing the gate drops them rather than letting a
            # check fire the moment the student sits down again.
            self._lean_since = None
            self._t6_at = None
            self._next_t4 = None
            return None
        self._lean_since = (self._lean_since or now) if posture == "LEAN_FORWARD" else None
        if self._next_t4 is None:
            if not self._first_t4_done and self._spot_checks() is not SpotChecks.off:
                self._next_t4 = now + _seconds(self._rng.uniform(*T4_INITIAL_DELAY_SECONDS))
            else:
                self._next_t4 = self._draw_t4(now)
        if self._open is not None:
            return None
        if self._t6_at is not None and now >= self._t6_at:
            self._t6_at = None
            return self._open_request(CheckTrigger.T6, now)
        if phone_hint and (
            self._last_hint is None or now < self._last_hint
            or (now - self._last_hint).total_seconds() >= LOCAL_HINT_COOLDOWN_SECONDS
        ):
            self._last_hint = now
            return self._open_request(CheckTrigger.T1, now)
        if (
            self._lean_since is not None
            and (now - self._lean_since).total_seconds() >= T1_LEAN_SECONDS
            and (self._last_t1 is None or now < self._last_t1 or (now - self._last_t1).total_seconds() >= T1_COOLDOWN_SECONDS)
        ):
            self._lean_since = None
            self._last_t1 = now
            return self._open_request(CheckTrigger.T1, now)
        if self._next_t4 is not None and now >= self._next_t4:
            self._first_t4_done = True
            self._next_t4 = self._draw_t4(now)  # no minimum gap: the next one is independent of this one
            return self._open_request(CheckTrigger.T4, now)
        return None

    def request_now(self, now: datetime, *, cmd_id: str | None = None) -> CheckRequest:
        with self._mutex:
            return self._request_now(now, cmd_id=cmd_id)

    def _request_now(self, now: datetime, *, cmd_id: str | None = None) -> CheckRequest:
        """T5: the student's "Check now" (once per minute) or a guardian's Peek (``cmd_id`` set).

        The caller has already checked the gates (an ACTIVE assignment, someone at the desk).
        """
        if not self._images_allowed():
            raise ChecksOff()
        if self._open is not None:
            raise CheckBusy()
        if cmd_id is None:
            last = self._last_student_t5
            if last is not None and last <= now < last + _seconds(T5_MIN_INTERVAL_SECONDS):
                raise CheckRateLimited()
            self._last_student_t5 = now
        return self._open_request(CheckTrigger.T5, now, cmd_id)

    def schedule_confirmation(self, at: datetime) -> None:
        """T6: a confirmation check 20 to 30 s after a first off-task verdict."""
        with self._mutex:
            low, high = T6_DELAY_SECONDS
            self._t6_at = at + _seconds(self._rng.uniform(low, high))

    def closed(self, check_id: str) -> None:
        with self._mutex:
            if check_id == self._open:
                self._open = None
