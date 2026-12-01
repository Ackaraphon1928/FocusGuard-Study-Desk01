"""Run activity checks: one at a time, on a worker thread, with the desk crop living only in RAM.

``ActivityService.tick`` is called once a second from the ParentSense runtime tick and only asks the
scheduler (cheap); a check itself runs on its own thread: take the newest frame and prediction, cut
a desk crop and call the vision API, hand the verdict to the router and close the check. The crop is
a local variable of that thread: it is never stored, logged, cached or put in an exception.

The camera's phone-in-hand signal is a tier-2 hint, not a verdict (spec v3 5.3 and 5.6): its rule is
uncalibrated, so it never becomes a ledger entry, an evidence photo or an alert by itself. It opens a
check (``tick``), and the check goes to the cloud (tier 3) like any other; only that verdict counts.
Without a cloud bridge, or with the day's budget used up, the check ends UNCLEAR with that reason.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import date, datetime
from typing import TYPE_CHECKING, Final, Literal

from parentsense_contracts.activity import Verdict
from parentsense_contracts.assignment import AssignmentState
from parentsense_contracts.family import FamilyRules
from parentsense_contracts.ledger import UnverifiedReason

from ...models import RuntimeState, SensorSnapshot
from ..inputs import ledger_input_from_state
from ..lifecycle import AssignmentManager
from ..views import CheckStatus
from . import tier2
from .client import VisionClient, unclear, vision_context
from .crop import desk_crop
from .router import ActivityRouter
from .scheduler import CheckRequest, CheckScheduler

if TYPE_CHECKING:
    from ...vision.service import DeskFrame

__all__ = ["ActivityService", "CheckNotAllowed"]

_log = logging.getLogger(__name__)
# Tracker states in which the camera is not moving: no pan tracker at all (None), idle, or centered.
_SETTLED: Final = frozenset({None, "IDLE", "CENTERED"})


class CheckNotAllowed(Exception):
    """A check cannot open now; the message says why, in words for the Console."""


class ActivityService:
    def __init__(
        self, *, scheduler: CheckScheduler, router: ActivityRouter, vision: VisionClient | None,
        desk: Callable[[], DeskFrame | None], manager: AssignmentManager,
        rules: Callable[[], FamilyRules | None], now: Callable[[], datetime],
        hint_desk: Callable[[], DeskFrame | None] | None = None,
    ) -> None:
        """``desk`` is read by a check's worker (it may latch the frame for evidence); ``hint_desk`` is the
        side-effect-free read the once-a-second tick uses to look for a phone hint (default: ``desk``)."""
        self._scheduler = scheduler
        self._router = router
        self._vision = vision
        self._desk = desk
        self._hint_desk = hint_desk if hint_desk is not None else desk
        self._manager = manager
        self._rules = rules
        self._now = now
        self._lock = threading.Lock()
        self._closed = False
        self._current: CheckRequest | None = None
        self._state: Literal["idle", "checking", "sent_to_cloud"] = "idle"
        self._opened_at: datetime | None = None
        self._last: Verdict | None = None
        self._budget_out: date | None = None  # the (UTC) day the cloud answered "budget exhausted"

    # -- opening ----------------------------------------------------------------------------

    @staticmethod
    def gate(state: RuntimeState) -> tuple[bool, str | None]:
        """Whether a check may look at the desk now, and if not, why (words for the Console)."""
        inp = ledger_input_from_state(state)
        runtime = state.get("vision_runtime", {})
        if not inp.present:
            if inp.chair_occupied is False and inp.person_seen:
                return False, "Chair says nobody is sitting"
            return False, "Nobody is at the desk"
        if inp.camera_moving or runtime.get("trackerState") not in _SETTLED:
            return False, "The camera is moving; try again in a moment"
        return True, None

    _gate = gate

    def tick(self, now: datetime, state: RuntimeState) -> None:
        """Once per second: open the check the scheduler asks for, if any. Cheap.

        Without a vision client (no cloud bridge), scheduled checks stay off: there is no tier 3 to
        ask, and an "Check now" then ends UNCLEAR/ai_unavailable.
        """
        if self._closed:
            return
        running = self._manager.active()
        active = running is not None and running.state is AssignmentState.ACTIVE and self._vision is not None
        gate_open, _ = self._gate(state)
        request = self._scheduler.tick(
            now, gate_open, state["sensors"]["posture"], active, phone_hint=active and self._phone_hint(now),
        )
        if request is not None and running is not None:
            self._open(request, running.assignment_id, state["sensors"], now)

    def _phone_hint(self, now: datetime) -> bool:
        """Whether the camera sees a phone in hand and the cloud could still be asked about it."""
        if self._budget_out == now.date():
            return False
        desk = self._hint_desk()
        return desk is not None and desk.phone_in_hand_agreement is not None

    def request_now(self, now: datetime, state: RuntimeState, *, cmd_id: str | None = None) -> CheckStatus:
        """T5: the student's "Check now" or a guardian's Peek (``cmd_id``).

        Raises ``CheckNotAllowed`` outside an ACTIVE assignment or while the desk cannot be seen, and
        the scheduler's ``CheckBusy``, ``CheckRateLimited`` and ``ChecksOff``.
        """
        running = self._manager.active()
        if running is None or running.state is not AssignmentState.ACTIVE:
            raise CheckNotAllowed("Checks run only while an assignment is running")
        gate_open, why = self._gate(state)
        if not gate_open:
            raise CheckNotAllowed(why or "The desk cannot be checked now")
        request = self._scheduler.request_now(now, cmd_id=cmd_id)
        return self._open(request, running.assignment_id, state["sensors"], now)

    def _open(
        self, request: CheckRequest, assignment_id: str, sensors: SensorSnapshot, now: datetime,
    ) -> CheckStatus:
        """Mark ``request`` open and start its worker; returns the status as the check began."""
        with self._lock:
            self._current = request
            self._state = "checking"
            self._opened_at = now
        opened = self.status()  # before the worker can finish: the caller sees "checking"
        worker = threading.Thread(
            target=self._run, args=(request, assignment_id, sensors), name="parentsense-check", daemon=True,
        )
        worker.start()
        return opened

    # -- the check --------------------------------------------------------------------------

    def _run(self, request: CheckRequest, assignment_id: str, sensors: SensorSnapshot) -> None:
        try:
            verdict = self._decide(request, assignment_id, sensors)
            if verdict.reason is UnverifiedReason.budget_exhausted:
                self._budget_out = self._now().date()
            with self._lock:
                self._last = verdict
            if not self._closed:
                self._router.on_verdict(verdict, self._now())
        except Exception as exc:  # never the exception text: it could echo a request
            _log.error("check %s failed: %s", request.check_id, type(exc).__name__)
        finally:
            with self._lock:
                self._scheduler.closed(request.check_id)
                if self._current is request:
                    self._current = None
                    self._state = "idle"
                    self._opened_at = None

    def _decide(self, request: CheckRequest, assignment_id: str, sensors: SensorSnapshot) -> Verdict:
        captured_at = self._now()
        desk = self._desk()
        if self._budget_out == captured_at.date():  # the cloud said "used up" today: send nothing, crop nothing
            return unclear(request, UnverifiedReason.budget_exhausted, captured_at, tier=1)
        if self._vision is None:  # no cloud bridge: tier 3 is unavailable, and nothing is cropped
            return unclear(request, UnverifiedReason.ai_unavailable, captured_at, tier=1)
        if desk is None:
            return unclear(request, UnverifiedReason.sensors_stale, captured_at, tier=1)
        try:
            crop = desk_crop(desk.image, desk.prediction)
        except Exception as exc:
            _log.error("check %s: the desk crop failed: %s", request.check_id, type(exc).__name__)
            return unclear(request, UnverifiedReason.ai_unavailable, captured_at, tier=1)
        finally:
            del desk
        if crop is None:
            return unclear(request, UnverifiedReason.no_person_seen, captured_at, tier=1)
        try:
            decided = tier2.decide(crop, request)
            if decided is not None:
                return decided
            with self._lock:
                self._state = "sent_to_cloud"
            return self._vision.check(crop, request, vision_context(sensors), assignment_id, captured_at=captured_at)
        finally:
            del crop

    # -- reading ----------------------------------------------------------------------------

    def status(self) -> CheckStatus:
        rules = self._rules()
        with self._lock:
            current = self._current
            budget_out = self._budget_out
            return CheckStatus(
                check_id=None if current is None else current.check_id, state=self._state,
                trigger=None if current is None else current.trigger, opened_at=self._opened_at,
                by_guardian=current is not None and current.cmd_id is not None, last=self._last,
                ai_images=rules is None or rules.ai_images,
                budget_left_today=0 if budget_out is not None and budget_out == self._now().date() else None,
            )

    def open_check_id(self) -> str | None:
        """Return the scheduler's current check, including one being opened."""
        return self._scheduler.open_check

    def close(self) -> None:
        self._closed = True
