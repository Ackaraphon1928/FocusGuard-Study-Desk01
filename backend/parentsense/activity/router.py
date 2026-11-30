"""Apply an activity verdict (spec v3 section 5.6): engine source, ledger, MQTT, confirmation, enforcement.

The router never raises: a failing part is logged and the others still run. A verdict carries no
image and the router reads none.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import datetime
from typing import Protocol

from parentsense_contracts.activity import ActivityLabel, CheckTrigger, Verdict

from ...engine import ACTIVITY_SOURCE, FocusGuardEngine
from ..cloud.publishers import PublishContext, Publishers
from ..lifecycle import AssignmentManager
from .constants import VERDICT_FRESH
from .scheduler import CheckScheduler

__all__ = ["ActivityRouter", "Enforcement", "NoEnforcement"]

_log = logging.getLogger(__name__)
_OFF_TASK_EPISODE = frozenset({ActivityLabel.PHONE_IN_USE, ActivityLabel.HEAD_DOWN})


class Enforcement(Protocol):
    def observe(self, v: Verdict, now: datetime) -> bool: ...


class NoEnforcement:
    """Never alerts; the policy used where the family rules are unknown."""

    def observe(self, v: Verdict, now: datetime) -> bool:
        return False


class ActivityRouter:
    def __init__(
        self, *, engine: FocusGuardEngine, manager: AssignmentManager, publishers: Publishers | None,
        scheduler: CheckScheduler, enforcement: Enforcement,
        context: Callable[[], PublishContext] | None = None,
    ) -> None:
        self._engine = engine
        self._manager = manager
        self._publishers = publishers
        self._scheduler = scheduler
        self._enforcement = enforcement
        self._context = context
        self._lock = threading.Lock()
        self._latest: datetime | None = None  # capture time of the newest verdict applied

    def on_verdict(self, v: Verdict, now: datetime) -> None:
        """Apply ``v``, received at ``now``; a verdict captured before the newest applied one is dropped.

        Order of arrival is not order of capture (a slow tier-3 reply can land after a newer verdict):
        the older one changes nothing, so the engine and the ledger keep the newer.
        """
        with self._lock:
            if self._latest is not None and v.captured_at < self._latest:
                _log.debug("check %s: dropped, a newer verdict was already applied", v.check_id)
                return
            self._latest = v.captured_at
        self._engine_source(v, now)
        self._step("ledger", lambda: self._manager.record_verdict(v))
        if self._publishers is not None and self._context is not None:
            context = self._context
            publishers = self._publishers
            self._step("publish", lambda: publishers.on_verdict(v, context()))
        # The buzzer needs two tier-3 verdicts (spec v3 5.6), so only a cloud verdict schedules the
        # confirmation; a local phone hint has already opened a cloud check (``ActivityService.tick``).
        if v.tier == 3 and v.label in _OFF_TASK_EPISODE and v.trigger is not CheckTrigger.T6:
            self._scheduler.schedule_confirmation(now)
        self._step("enforcement", lambda: self._enforcement.observe(v, now))

    def _engine_source(self, v: Verdict, now: datetime) -> None:
        captured = v.captured_at.timestamp()
        payload = {
            "activity": v.label.value, "activity_confidence": v.confidence, "activity_tier": v.tier,
            "activity_check_id": v.check_id, "phone_parked": v.phone_parked,
        }
        try:
            self._engine.ingest_internal(
                ACTIVITY_SOURCE, payload, now.timestamp(), captured=captured,
                valid_until=captured + VERDICT_FRESH.total_seconds(),
            )
        except ValueError as exc:
            _log.warning("check %s: the engine did not accept the verdict: %s", v.check_id, exc)

    @staticmethod
    def _step(name: str, work: Callable[[], object]) -> None:
        try:
            work()
        except Exception:
            _log.exception("activity verdict: %s failed", name)
