"""The ParentSense runtime: the only ParentSense code that reads the clock.

``ParentSenseRuntime`` owns the assignment store, manager, window lock and Console PIN. The
backend's runtime loop calls ``tick`` about every 0.25 s; the ledger wants one tick per second, so
``tick`` feeds the manager once per new whole second of wall time (ruling R35).
"""

from __future__ import annotations

import json
import logging
import math
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final, cast

from fastapi import APIRouter
from parentsense_contracts.assignment import Assignment, AssignmentKind, AssignmentState
from parentsense_contracts.family import FamilyRules
from parentsense_contracts.ledger import LedgerCategory, LedgerTotals

from ..config import parentsense_fixture
from ..engine import FocusGuardEngine
from ..models import RuntimeState
from ..storage import Store
from .api import build_router
from .clock import ClockStatus
from .inputs import ledger_input_from_state
from .ledger import EvidenceLedger
from .lifecycle import AssignmentManager, AssignmentNotFound
from .lock import WindowLock
from .pin import AdminSessions, PinStore
from .store import AssignmentStore, bangkok_today, load_fixture
from .summary import conditions_from_store
from .views import AssignmentView, GuardianView, LedgerView, LiveStatus, PairingView

__all__ = ["ParentSenseRuntime"]

_log = logging.getLogger(__name__)
_MAX_CATCH_UP: Final = 60  # seconds of stall to replay; a bigger gap is a clock jump
_SECOND: Final = timedelta(seconds=1)
_SWITCH_RETRY: Final = timedelta(seconds=5)  # between attempts to move a running assignment onto hardware
_RULES_KEY: Final = "family_rules"
_SHARING_PAUSED_KEY: Final = "sharing_paused"
_SELF_SHARING_KEY: Final = "self_sharing"
_ALWAYS_SHARED: Final[tuple[str, ...]] = (
    "Assignment status and window summaries",
    "Desk health (online, versions, clock sync, lock status; never whether someone is seated)",
)
_DURING_ASSIGNMENT: Final[tuple[str, ...]] = (
    "Chair seat and movement summaries",
    "Room temperature, humidity and noise level",
    "Posture label and tracking state",
    "What the desk judged you were doing, with how sure it was",
)
_SELF_TIME: Final[dict[str, str]] = {
    "posture": "Posture and chair summaries, in self time",
    "environment": "Room temperature, humidity and noise level, in self time",
    "session_reports": "Study session reports, in self time",
}


class ParentSenseRuntime:
    def __init__(
        self,
        *,
        db_path: Path | str,
        engine: FocusGuardEngine,
        store: Store,
        clock: ClockStatus,
        dev: bool,
        state: Callable[[], RuntimeState] | None = None,
        switch_mode: Callable[[str], Awaitable[object]] | None = None,
        preview_off: Callable[[], Awaitable[object]] | None = None,
    ) -> None:
        self._engine = engine
        self._dev = dev
        self._switch_mode = switch_mode
        self._preview_off = preview_off
        # Without the backend's runtime the engine's own state is used; it has no chair or camera
        # sections, which the ledger input reads as "no usable reading".
        self._state = state or (lambda: cast(RuntimeState, engine.state(time.time())))
        self._store = AssignmentStore(db_path)
        self._manager = AssignmentManager(self._store, clock, conditions=conditions_from_store(store))
        self._lock = WindowLock(self._manager)
        self._pins = PinStore(self._store)
        self._sessions = AdminSessions()
        self._last_fed = math.floor(time.time())
        self._closed = False
        self._switch_tried: datetime | None = None  # the last attempt to leave demo mode in a window
        self._manager.recover(self.now())
        # Ledger labels never precede what a recovered ledger already holds, even when the clock
        # came back behind the checkpoint.
        self._last_at: datetime | None = self._manager.horizon()
        # A recovered running assignment starts a window like any other: no camera preview in it.
        self._preview_pending = self._manager.active() is not None
        fixture = parentsense_fixture()
        if fixture is not None:
            loaded = load_fixture(self._store, fixture, today=bangkok_today(self.now()))
            _log.info("loaded %d new demo assignments from %s", loaded, fixture)

    # -- parts ------------------------------------------------------------------------------

    @property
    def manager(self) -> AssignmentManager:
        return self._manager

    @property
    def lock(self) -> WindowLock:
        return self._lock

    @property
    def pins(self) -> PinStore:
        return self._pins

    @property
    def sessions(self) -> AdminSessions:
        return self._sessions

    @property
    def store(self) -> AssignmentStore:
        return self._store

    def router(self) -> APIRouter:
        return build_router()

    def close(self) -> None:
        """Checkpoint the running ledgers (a clean shutdown drops no seconds), then close the store."""
        if self._closed:
            return
        self._closed = True
        try:
            self._manager.checkpoint_running(self.now())
        except Exception:
            _log.exception("final ledger checkpoint failed")
        self._store.close()

    @staticmethod
    def now() -> datetime:
        return datetime.fromtimestamp(time.time(), UTC)

    # -- the tick ---------------------------------------------------------------------------

    async def tick(self, now: datetime) -> None:
        """Feed the manager once per new whole second; see the module docstring."""
        await self._keep_on_hardware(now)
        if self._preview_pending:
            await self._try_preview_off()
        wall = math.floor(now.timestamp())
        gap = wall - self._last_fed
        if gap == 0:
            return
        if 0 < gap <= _MAX_CATCH_UP:
            seconds = list(range(self._last_fed + 1, wall + 1))
        else:
            _log.warning("wall clock jumped by %d s; feeding one second", gap)
            seconds = [wall]
        inp = ledger_input_from_state(self._state())
        for second in seconds:
            at = datetime.fromtimestamp(second, UTC)
            if self._last_at is not None and at <= self._last_at:
                at = self._last_at + _SECOND  # labels never collide or go backwards
            transitions = self._manager.tick(at, inp)
            self._last_at = at
            self._last_fed = second  # per second: a failure later in a catch-up drops nothing
            if any(t.reason == "auto_start" for t in transitions):
                await self._try_hardware(now)
                self._preview_pending = True
                await self._try_preview_off()

    async def ensure_hardware(self) -> None:
        """Outside a development build an assignment runs on hardware data, never the simulator
        (spec §3.3): leave demo mode through the runtime's own mode path (camera, chair, outputs)."""
        if not self._dev and self._engine.mode == "demo" and self._switch_mode is not None:
            _log.info("an assignment starts in demo mode; switching the desk to hardware")
            await self._switch_mode("hardware")

    async def _try_hardware(self, now: datetime) -> None:
        self._switch_tried = now
        try:
            await self.ensure_hardware()
        except Exception:
            _log.exception("could not switch the desk to hardware; retrying")

    async def _keep_on_hardware(self, now: datetime) -> None:
        """A running assignment never stays on simulator data (spec §3.3). A restart can resume one
        in demo mode, and a failed switch must be retried (``POST /api/mode`` is locked): try again
        at most once per ``_SWITCH_RETRY``."""
        if self._dev or self._switch_mode is None or self._engine.mode != "demo":
            return
        if self._switch_tried is not None and now - self._switch_tried < _SWITCH_RETRY:
            return
        if self._manager.active() is not None:
            await self._try_hardware(now)

    async def _try_preview_off(self) -> None:
        """The camera preview is off in a window (spec §3.3); a failure is retried on later ticks."""
        if self._preview_off is None or self._manager.active() is None:
            self._preview_pending = False
            return
        try:
            await self._preview_off()
            self._preview_pending = False
        except Exception:
            self._preview_pending = True
            _log.exception("could not turn the camera preview off; retrying")

    async def start(self, assignment_id: str) -> Assignment:
        """Start an assignment, first leaving demo mode when that is required."""
        known = self._store.get(assignment_id)
        if known is not None and known.state is AssignmentState.SCHEDULED:
            await self.ensure_hardware()
        started = self._manager.start(assignment_id, self.now())
        self._preview_pending = True
        await self._try_preview_off()
        return started

    # -- views ------------------------------------------------------------------------------

    def assignment_view(self, a: Assignment) -> AssignmentView:
        ledger = self._manager.ledger(a.assignment_id)
        totals = None if ledger is None else ledger.totals()
        current = None
        if ledger is not None and a.state in {AssignmentState.ACTIVE, AssignmentState.PAUSED}:
            current = self._live_status(a, ledger, totals)
        return AssignmentView(**dict(a), ledger=totals, current=current)

    def _live_status(self, a: Assignment, ledger: EvidenceLedger, totals: LedgerTotals | None) -> LiveStatus | None:
        runs = ledger.runs()
        if not runs or totals is None:
            return None
        counted = LedgerCategory.paused, LedgerCategory.offline
        elapsed = sum(seconds for category, seconds in totals.seconds.items() if category not in counted)
        if a.kind is AssignmentKind.study_block:
            remaining = max(0, a.expected_minutes * 60 - elapsed)
        else:
            remaining = max(0, int((a.due_by - self.now()).total_seconds()))
        last = runs[-1]
        return LiveStatus(
            category=last.category, reason=last.reason, since=last.start,
            elapsed_seconds=elapsed, remaining_seconds=remaining,
        )

    def ledger_view(self, assignment_id: str) -> LedgerView:
        a = self._store.get(assignment_id)
        if a is None:
            raise AssignmentNotFound(assignment_id)
        ledger = self._manager.ledger(assignment_id) or EvidenceLedger(assignment_id, a.attempt, self.now())
        return LedgerView(
            assignment_id=assignment_id, attempt=ledger.attempt, totals=ledger.totals(),
            runs=ledger.runs(), provisional_seconds=ledger.provisional_seconds(),
        )

    def family_rules(self) -> FamilyRules | None:
        raw = self._store.get_kv(_RULES_KEY)
        if raw is None:
            return None
        try:
            return FamilyRules.model_validate_json(raw)
        except ValueError:
            _log.warning("stored family rules are invalid; ignoring them")
            return None

    def guardian_view(self) -> GuardianView:
        running = self._manager.active()
        paused = self._store.get_kv(_SHARING_PAUSED_KEY)
        return GuardianView(
            rules=self.family_rules(),
            active=None if running is None else self.assignment_view(running),
            sharing_paused=paused is not None and paused.strip().lower() in {"1", "true"},
            shares=self._shares(),
        )

    def _shares(self) -> list[str]:
        lines: list[str] = list(_ALWAYS_SHARED)
        if self._manager.locking() is not None:
            return lines + list(_DURING_ASSIGNMENT)
        raw = self._store.get_kv(_SELF_SHARING_KEY)
        parsed: object = {}
        try:
            parsed = cast(object, json.loads(raw)) if raw else {}
        except ValueError:
            pass
        enabled = cast("dict[str, object]", parsed) if isinstance(parsed, dict) else {}
        return lines + [text for key, text in _SELF_TIME.items() if enabled.get(key) is True]

    def pairing_view(self) -> PairingView:
        return PairingView(
            paired=False, pin_set=self._pins.is_set(), code=None, expires_at=None,
            household_name=None, student_name=None,
        )
