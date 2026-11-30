"""The edge's assignment state machine (spec §3.2).

``AssignmentManager`` owns every state change of an assignment. Components never read the clock:
each method takes ``now`` (aware UTC) from its caller. All mutators and ``tick`` share one
re-entrant lock; every change goes through ``_transition`` which checks the contract's
``can_transition``, persists the assignment, records the ``Transition`` and tells listeners.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Final

from parentsense_contracts.assignment import (
    LATE_WINDOW,
    Assignment,
    AssignmentKind,
    AssignmentState,
    can_transition,
)
from parentsense_contracts.shadow import Decision
from pydantic import ValidationError

from .clock import ClockStatus
from .store import AssignmentStore
from .types import Transition

__all__ = [
    "AssignmentConflict",
    "AssignmentManager",
    "AssignmentNotFound",
    "Transition",
]

_log = logging.getLogger(__name__)
_S = AssignmentState
_RUNNING: Final = frozenset({_S.ACTIVE, _S.PAUSED})

# ``AssignmentManager.list`` shadows the builtin inside the class body, so annotate with aliases.
AssignmentList = list[Assignment]
TransitionList = list[Transition]


class AssignmentConflict(Exception):
    """The requested change is not allowed from the assignment's current state or schedule."""


class AssignmentNotFound(Exception):
    """No assignment with that id."""


class AssignmentManager:
    def __init__(self, store: AssignmentStore, clock: ClockStatus, *, auto_start: bool = True) -> None:
        self._store = store
        self._clock = clock
        self._auto_start = auto_start
        self._lock = threading.RLock()
        self._listeners: list[Callable[[Transition], None]] = []
        self._unsynced: set[str] = set()  # ids whose current attempt saw an unsynced clock

    def on_transition(self, cb: Callable[[Transition], None]) -> None:
        with self._lock:
            self._listeners.append(cb)

    # -- reads ------------------------------------------------------------------------------

    def list(self) -> AssignmentList:
        return self._store.all()

    def active(self) -> Assignment | None:
        for a in self._store.all():
            if a.state in _RUNNING:
                return a
        return None

    def clock_unsynced(self, assignment_id: str) -> bool:
        """True when the current attempt started, or counted a tick, with an unsynced clock."""
        with self._lock:
            self._get(assignment_id)
            return assignment_id in self._unsynced

    # -- student actions --------------------------------------------------------------------

    def mark_seen(self, assignment_id: str, now: datetime) -> Assignment:
        with self._lock:
            a = self._get(assignment_id)
            if a.seen_at is None:
                a = a.model_copy(update={"seen_at": now})
                self._store.save(a)
            return a

    def start(self, assignment_id: str, now: datetime) -> Assignment:
        with self._lock:
            a = self._get(assignment_id)
            self._start(a, now, "student_start")
            return self._get(assignment_id)

    def pause(self, assignment_id: str, now: datetime) -> Assignment:
        with self._lock:
            a = self._get(assignment_id)
            if a.state is not _S.ACTIVE:
                raise AssignmentConflict(f"cannot pause an assignment that is {a.state}")
            self._transition(a, _S.PAUSED, now, "student_pause")
            return self._get(assignment_id)

    def resume(self, assignment_id: str, now: datetime) -> Assignment:
        with self._lock:
            a = self._get(assignment_id)
            if a.state is not _S.PAUSED:
                raise AssignmentConflict(f"cannot resume an assignment that is {a.state}")
            self._transition(a, _S.ACTIVE, now, "student_resume")
            return self._get(assignment_id)

    def finish(self, assignment_id: str, now: datetime) -> Assignment:
        with self._lock:
            a = self._get(assignment_id)
            if a.kind is not AssignmentKind.study_block:
                raise AssignmentConflict("only a study block can be finished; hand homework in")
            self._transition(a, _S.FINISHED, now, "student_finish")
            return self._get(assignment_id)

    def begin_handin(self, assignment_id: str, now: datetime) -> Assignment:
        with self._lock:
            a = self._get(assignment_id)
            if a.kind is not AssignmentKind.homework:
                raise AssignmentConflict("a study block has no hand-in")
            if a.state is _S.OVERDUE and not (a.allow_late and now <= a.due_by + LATE_WINDOW):
                raise AssignmentConflict("the late hand-in window is closed")
            self._transition(a, _S.HANDIN_PENDING, now, "handin_begin")
            return self._get(assignment_id)

    def cancel_handin(self, assignment_id: str, now: datetime) -> Assignment:
        with self._lock:
            a = self._get(assignment_id)
            if a.state is _S.HANDIN_PENDING and self._running_other_than(assignment_id):
                raise AssignmentConflict("another assignment is running")
            self._transition(a, _S.ACTIVE, now, "handin_cancel")
            return self._get(assignment_id)

    def handin_recorded(self, assignment_id: str, now: datetime) -> Assignment:
        with self._lock:
            a = self._get(assignment_id)
            self._transition(a, _S.SUBMITTED, now, "handin_recorded")
            return self._get(assignment_id)

    # -- guardian actions -------------------------------------------------------------------

    def apply_decision(self, assignment_id: str, decision: Decision, now: datetime) -> Assignment:
        with self._lock:
            a = self._get(assignment_id)
            if decision.action == "ACCEPT":
                self._transition(a, _S.ACCEPTED, now, "guardian_accept")
            else:
                if decision.due_by is None:
                    raise AssignmentConflict("a REDO decision needs a new due_by")
                if decision.due_by <= a.start_after:
                    raise AssignmentConflict("due_by must be after start_after")
                self._transition(
                    a,
                    _S.SCHEDULED,
                    now,
                    "guardian_redo",
                    {"redo_count": a.redo_count + 1, "due_by": decision.due_by},
                )
            return self._get(assignment_id)

    def cancel(self, assignment_id: str, now: datetime) -> Assignment:
        with self._lock:
            a = self._get(assignment_id)
            self._transition(a, _S.CANCELLED, now, "guardian_cancel")
            return self._get(assignment_id)

    def upsert_from_cloud(self, a: Assignment) -> Assignment:
        """Apply a cloud edit. The edge keeps its own ``state``, ``redo_count`` and ``seen_at``,
        and a running attempt keeps its ``start_after``."""
        with self._lock:
            local = self._store.get(a.assignment_id)
            if local is None:
                self._store.save(a)
                return a
            keep: dict[str, object] = {
                "state": local.state,
                "redo_count": local.redo_count,
                "seen_at": local.seen_at,
            }
            if local.state in _RUNNING:
                keep["start_after"] = local.start_after
            try:
                merged = Assignment.model_validate(a.model_dump() | keep, strict=False)
            except ValidationError as exc:
                raise AssignmentConflict(f"cloud edit rejected: {exc}") from exc
            self._store.save(merged)
            return merged

    # -- the clock tick ---------------------------------------------------------------------

    def tick(self, now: datetime, present: bool) -> TransitionList:
        """Enforce ``due_by`` (synced clock only), then auto-start the next item if allowed."""
        with self._lock:
            synced = self._clock.synced()
            out: TransitionList = []
            if not synced:
                for a in self._store.all():
                    if a.state is _S.ACTIVE:
                        self._unsynced.add(a.assignment_id)
                return out
            for a in self._store.all():
                if now < a.due_by or a.state not in {_S.SCHEDULED, *_RUNNING}:
                    continue
                if a.state in _RUNNING and a.kind is AssignmentKind.study_block:
                    to = _S.FINISHED
                else:
                    to = _S.OVERDUE
                out.append(self._transition(a, to, now, "due_by"))
            if self._auto_start and present and self.active() is None:
                due = [
                    a
                    for a in self._store.all()
                    if a.state is _S.SCHEDULED and a.start_after <= now <= a.due_by
                ]
                if due:
                    first = min(due, key=lambda a: (a.due_by, a.start_after, a.assignment_id))
                    out.append(self._start(first, now, "auto_start"))
            return out

    # -- internals --------------------------------------------------------------------------

    def _get(self, assignment_id: str) -> Assignment:
        a = self._store.get(assignment_id)
        if a is None:
            raise AssignmentNotFound(assignment_id)
        return a

    def _running_other_than(self, assignment_id: str) -> bool:
        return any(a.state in _RUNNING and a.assignment_id != assignment_id for a in self._store.all())

    def _start(self, a: Assignment, now: datetime, reason: str) -> Transition:
        if now >= a.due_by:
            raise AssignmentConflict("it is past due_by")
        if self._running_other_than(a.assignment_id):
            raise AssignmentConflict("another assignment is already running")
        # A new attempt begins: the flag restarts from this moment's clock state, and is set
        # before listeners hear about the start.
        return self._transition(a, _S.ACTIVE, now, reason, unsynced=not self._clock.synced())

    def _transition(
        self,
        a: Assignment,
        to: AssignmentState,
        now: datetime,
        reason: str,
        update: Mapping[str, object] | None = None,
        unsynced: bool | None = None,
    ) -> Transition:
        if not can_transition(a.state, to):
            raise AssignmentConflict(f"cannot go from {a.state} to {to}")
        new = a.model_copy(update={**(update or {}), "state": to})
        t = Transition(a.assignment_id, new.attempt, a.state, to, now, reason)
        self._store.save(new)
        self._store.record_transition(t)
        # Settle the per-attempt flag before listeners run: a REDO ends the attempt (flag
        # dropped), a start sets it from the clock; listeners then read the new attempt's value.
        if to is _S.SCHEDULED:
            self._unsynced.discard(a.assignment_id)
        elif unsynced is True:
            self._unsynced.add(a.assignment_id)
        elif unsynced is False:
            self._unsynced.discard(a.assignment_id)
        for listener in list(self._listeners):
            try:
                listener(t)
            except Exception:
                _log.exception("assignment transition listener failed")
        return t
