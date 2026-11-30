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
from parentsense_contracts.activity import Verdict
from parentsense_contracts.ledger import ConditionsSummary, WindowSummary
from parentsense_contracts.shadow import Decision
from pydantic import ValidationError

from .clock import ClockStatus
from .inputs import LedgerInput
from .ledger import EvidenceLedger
from .store import AssignmentStore
from .summary import EMPTY_CONDITIONS, ConditionsProvider, build_window_summary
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
_LOCKING: Final = _RUNNING | {_S.HANDIN_PENDING}  # the window lock holds until the hand-in resolves
_CLOSING: Final = frozenset({_S.FINISHED, _S.OVERDUE, _S.SUBMITTED, _S.CANCELLED})  # may carry a WindowSummary
CHECKPOINT_EVERY_S: Final = 10  # ledger seconds between checkpoints

# ``AssignmentManager.list`` shadows the builtin inside the class body, so annotate with aliases.
AssignmentList = list[Assignment]
TransitionList = list[Transition]


class AssignmentConflict(Exception):
    """The requested change is not allowed from the assignment's current state or schedule."""


class AssignmentNotFound(Exception):
    """No assignment with that id."""


class AssignmentManager:
    def __init__(
        self,
        store: AssignmentStore,
        clock: ClockStatus,
        *,
        auto_start: bool = True,
        conditions: ConditionsProvider | None = None,
    ) -> None:
        self._store = store
        self._clock = clock
        self._conditions = conditions
        self._auto_start = auto_start
        self._lock = threading.RLock()
        self._listeners: list[Callable[[Transition], None]] = []
        self._unsynced: set[str] = set()  # ids whose current attempt saw an unsynced clock
        self._ledgers: dict[str, EvidenceLedger] = {}  # newest attempt's ledger per assignment
        self._since_checkpoint: dict[str, int] = {}  # ledger seconds since the last checkpoint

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

    def locking(self) -> Assignment | None:
        """The assignment that locks the desk's settings: ACTIVE, PAUSED or HANDIN_PENDING."""
        with self._lock:
            for a in self._store.all():
                if a.state in _LOCKING:
                    return a
        return None

    def clock_unsynced(self, assignment_id: str) -> bool:
        """True when the current attempt started, or counted a tick, with an unsynced clock."""
        with self._lock:
            self._get(assignment_id)
            return assignment_id in self._unsynced

    def ledger(self, assignment_id: str, attempt: int | None = None) -> EvidenceLedger | None:
        """The evidence ledger of an attempt (default: the newest one that has a ledger), or
        ``None`` when the assignment is unknown or has no ledger yet.

        A running attempt's live ledger is returned as is (not a copy); a closed attempt's is
        loaded from its last checkpoint, which every transition writes.
        """
        with self._lock:
            a = self._store.get(assignment_id)
            if a is None:
                return None
            live = self._ledgers.get(assignment_id)
            if live is not None and attempt in {None, live.attempt}:
                return live
            for n in [attempt] if attempt is not None else range(a.attempt, 0, -1):
                loaded = self._store.load_ledger(assignment_id, n)
                if loaded is not None:
                    return EvidenceLedger.restore(loaded[0])
            return None

    # -- ledger inputs ----------------------------------------------------------------------

    def record_lock_violation(self, now: datetime, route: str) -> None:
        """A lock-guarded route was refused while an assignment's window is open; no-op without one.

        While ACTIVE or PAUSED the violation also marks a ledger second. While HANDIN_PENDING the
        ledger is not fed, so it is only counted (and checkpointed) for the window summary.
        """
        with self._lock:
            a = self.locking()
            if a is None:
                return
            _log.info("lock violation on %s during %s", route, a.assignment_id)
            ledger = self._running_ledger(a, now)
            if a.state in _RUNNING:
                ledger.record_lock_violation(now)
            else:
                ledger.count_lock_violation()
                self._checkpoint(a.assignment_id, now)

    def record_verdict(self, v: Verdict) -> None:
        """An activity verdict for the running assignment; no-op without one."""
        with self._lock:
            a = self.active()
            if a is not None:
                self._running_ledger(a, v.captured_at).record_verdict(v)

    # -- recovery ---------------------------------------------------------------------------

    def recover(self, now: datetime) -> TransitionList:
        """Resume a running attempt after a restart (call once, before the first ``tick``).

        The ledger comes back from its last checkpoint and the time since then is recorded as one
        ``offline`` run (``checkpoint_at`` .. ``now``); a checkpoint at ``now`` follows, so a
        second restart adds only its own downtime. An attempt with no checkpoint (it started but
        the process died before the first write) gets a fresh ledger that begins at its start
        transition, or at ``now`` if that is unknown, with nothing offline to add. A ledger
        already in memory is left alone. Returns no transitions: a ``due_by`` that passed while
        the desk was off is enforced by the next ``tick``.
        """
        with self._lock:
            for a in self._store.all():
                if a.state not in _RUNNING or a.assignment_id in self._ledgers:
                    continue
                loaded = self._store.load_ledger(a.assignment_id, a.attempt)
                checkpoint_time = now
                if loaded is None:
                    self._ledgers[a.assignment_id] = EvidenceLedger(
                        a.assignment_id, a.attempt, self._attempt_started_at(a) or now
                    )
                else:
                    snapshot, checkpoint_at = loaded
                    ledger = EvidenceLedger.restore(snapshot)
                    if now < checkpoint_at:
                        # The clock is behind the checkpoint: ledger time must not run backwards,
                        # so no offline run is added and the attempt is flagged.
                        _log.warning(
                            "clock is %s behind the checkpoint of %s; adding no offline run",
                            checkpoint_at - now, a.assignment_id,
                        )
                        self._unsynced.add(a.assignment_id)
                        checkpoint_time = checkpoint_at  # a later restart must not count these seconds as downtime
                    else:
                        ledger.add_offline(checkpoint_at, int((now - checkpoint_at).total_seconds()))
                    self._ledgers[a.assignment_id] = ledger
                    if snapshot.clock_unsynced:
                        self._unsynced.add(a.assignment_id)
                self._checkpoint(a.assignment_id, checkpoint_time)
            return []

    def horizon(self) -> datetime | None:
        """The newest ledger second among the running attempts' ledgers (none: no ledger yet)."""
        with self._lock:
            known = [
                h
                for a in self._store.all()
                if a.state in _RUNNING and (ledger := self._ledgers.get(a.assignment_id)) is not None
                and (h := ledger.horizon) is not None
            ]
            return max(known, default=None)

    def checkpoint_running(self, now: datetime) -> None:
        """Write a checkpoint for every running attempt (a clean shutdown loses no seconds)."""
        with self._lock:
            for a in self._store.all():
                ledger = self._ledgers.get(a.assignment_id)
                if a.state in _RUNNING and ledger is not None:
                    # Never behind what the ledger holds, even if the clock stepped back meanwhile.
                    self._checkpoint(a.assignment_id, max(now, ledger.horizon or now))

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
                self._transition(a, _S.ACCEPTED, now, "guardian_accept", decision=decision)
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
                    decision=decision,
                )
            return self._get(assignment_id)

    def handin_decision(self, assignment_id: str, attempt: int) -> Decision | None:
        return self._store.handin_decision(assignment_id, attempt)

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

    def tick(self, now: datetime, inp: LedgerInput) -> TransitionList:
        """One second of the edge loop: enforce ``due_by`` and auto-start (synced clock only),
        then add the second to the running assignment's ledger (synced or not)."""
        with self._lock:
            synced = self._clock.synced()
            out: TransitionList = []
            if synced:
                self._enforce_due_by(now, out)
                if self._auto_start and inp.present and self.locking() is None:
                    due = [
                        a
                        for a in self._store.all()
                        if a.state is _S.SCHEDULED and a.start_after <= now <= a.due_by
                    ]
                    if due:
                        first = min(due, key=lambda a: (a.due_by, a.start_after, a.assignment_id))
                        out.append(self._start(first, now, "auto_start"))
            a = self.active()
            if a is not None:
                if not synced:
                    self._unsynced.add(a.assignment_id)
                self._running_ledger(a, now).add_second(now, inp, a.state)
                count = self._since_checkpoint.get(a.assignment_id, 0) + 1
                self._since_checkpoint[a.assignment_id] = count
                if count >= CHECKPOINT_EVERY_S:
                    self._checkpoint(a.assignment_id, now)
            return out

    def _enforce_due_by(self, now: datetime, out: TransitionList) -> None:
        for a in self._store.all():
            if now < a.due_by or a.state not in {_S.SCHEDULED, *_RUNNING}:
                continue
            if a.state in _RUNNING and a.kind is AssignmentKind.study_block:
                to = _S.FINISHED
            else:
                to = _S.OVERDUE
            out.append(self._transition(a, to, now, "due_by"))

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
        *, decision: Decision | None = None,
    ) -> Transition:
        if not can_transition(a.state, to):
            raise AssignmentConflict(f"cannot go from {a.state} to {to}")
        new = a.model_copy(update={**(update or {}), "state": to})
        t = Transition(a.assignment_id, new.attempt, a.state, to, now, reason, self._close_summary(a, to, now))
        self._store.save_with_transition(new, t, decision=(a.attempt, decision) if decision is not None else None)
        # Settle the per-attempt flag before listeners run: a REDO ends the attempt (flag
        # dropped), a start sets it from the clock; listeners then read the new attempt's value.
        if to is _S.SCHEDULED:
            self._unsynced.discard(a.assignment_id)
        elif unsynced is True:
            self._unsynced.add(a.assignment_id)
        elif unsynced is False:
            self._unsynced.discard(a.assignment_id)
        self._ledger_transition(a, to, now)
        for listener in list(self._listeners):
            try:
                listener(t)
            except Exception:
                _log.exception("assignment transition listener failed")
        return t

    # -- ledger plumbing --------------------------------------------------------------------

    def _close_summary(self, a: Assignment, to: AssignmentState, now: datetime) -> WindowSummary | None:
        """The window summary for a transition that ends an attempt that has a ledger, else None.

        ``a`` is the assignment before the change, so ``a.attempt`` is the attempt that ends. An
        attempt that never started (SCHEDULED, or one a REDO just opened) has no ledger. The
        unsynced flag is the manager's, or the ledger's persisted one after a restart."""
        if to not in _CLOSING:
            return None
        ledger = self.ledger(a.assignment_id, a.attempt)
        if ledger is None:
            return None
        return build_window_summary(
            a,
            ledger,
            to,
            now,
            self._conditions_for(ledger.started_at, now),
            clock_unsynced=a.assignment_id in self._unsynced or ledger.clock_unsynced,
        )

    def _conditions_for(self, start: datetime, end: datetime) -> ConditionsSummary:
        if self._conditions is None:
            return EMPTY_CONDITIONS
        try:
            return self._conditions(start, end)
        except Exception:  # a failing store must not stop the attempt from closing
            _log.exception("conditions for the window summary failed")
            return EMPTY_CONDITIONS

    def _ledger_transition(self, a: Assignment, to: AssignmentState, now: datetime) -> None:
        """Start the attempt's ledger on its start transition; checkpoint on every transition."""
        if to is _S.ACTIVE and a.state is _S.SCHEDULED:
            ledger = EvidenceLedger(a.assignment_id, a.attempt, now)
            ledger.clock_unsynced = a.assignment_id in self._unsynced
            self._ledgers[a.assignment_id] = ledger
            self._since_checkpoint[a.assignment_id] = 0
        if a.assignment_id in self._ledgers:
            self._checkpoint(a.assignment_id, now)

    def _running_ledger(self, a: Assignment, now: datetime) -> EvidenceLedger:
        """The running attempt's ledger; made (from its checkpoint, else fresh) if missing."""
        ledger = self._ledgers.get(a.assignment_id)
        if ledger is None:
            loaded = self._store.load_ledger(a.assignment_id, a.attempt)
            if loaded is None:
                ledger = EvidenceLedger(a.assignment_id, a.attempt, self._attempt_started_at(a) or now)
            else:
                ledger = EvidenceLedger.restore(loaded[0])
                if ledger.clock_unsynced:
                    self._unsynced.add(a.assignment_id)
            self._ledgers[a.assignment_id] = ledger
        return ledger

    def _attempt_started_at(self, a: Assignment) -> datetime | None:
        for t in reversed(self._store.transitions(a.assignment_id)):
            if t.attempt == a.attempt and t.from_state is _S.SCHEDULED and t.to_state is _S.ACTIVE:
                return t.at
        return None

    def _checkpoint(self, assignment_id: str, at: datetime) -> None:
        ledger = self._ledgers[assignment_id]
        if assignment_id in self._unsynced:
            ledger.clock_unsynced = True  # never cleared here: a REDO drops the set entry, not the history
        self._since_checkpoint[assignment_id] = 0
        try:
            self._store.save_ledger(assignment_id, ledger.attempt, ledger.snapshot(), at)
        except Exception:  # a failed write must not stop the tick; the next checkpoint retries
            _log.exception("ledger checkpoint failed for %s", assignment_id)
