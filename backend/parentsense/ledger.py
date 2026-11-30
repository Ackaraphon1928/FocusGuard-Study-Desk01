"""The evidence ledger: every second of an assignment attempt gets one category (spec §6.3).

Reading of §6.3 decided by the plan ("bracketing"): a verdict at second ``t`` opens a pending span
``(since=t, label)``. The seconds after it are classified normally (present with nothing proving
the activity -> ``unverified/no_check``). When the next verdict arrives within ``bracket_max_gap_s``
with the same label, the span's ``unverified/no_check`` seconds are reclassified to the label's
category (``UNCLEAR`` -> ``unverified`` with the verdict's reason). Seconds with any other
unverified reason stay as they are. A break, paused or offline second, or a ``NO_PERSON`` /
``UNKNOWN`` posture, closes the span unresolved, as does the gap running out. ``SCREEN_WORK``
maps to ``screen`` and is never counted as verified.

The ledger never reads the clock: every method takes the time it needs. Seconds are keyed by the
floor of their timestamp; one ``add_second`` call adds one second. A verdict's ``captured_at``
maps to the floor of its second, so a verdict that arrives after the tick of the same second
still opens its span at that second.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime

from parentsense_contracts.activity import ACTIVITY_CATEGORY, ActivityLabel, Verdict
from parentsense_contracts.assignment import AssignmentState
from parentsense_contracts.ledger import LedgerCategory, LedgerRun, LedgerTotals, UnverifiedReason

from .inputs import LedgerInput
from .types import LedgerSnapshot

__all__ = ["EvidenceLedger"]

_C = LedgerCategory
_R = UnverifiedReason
_CLOSING_POSTURES = frozenset({"NO_PERSON", "UNKNOWN"})


def _sec(moment: datetime) -> int:
    return math.floor(moment.timestamp())


def _moment(sec: int) -> datetime:
    return datetime.fromtimestamp(sec, UTC)


@dataclass
class _Run:
    category: LedgerCategory
    reason: UnverifiedReason | None
    start: int
    seconds: int

    @property
    def end(self) -> int:
        return self.start + self.seconds

    def is_no_check(self) -> bool:
        return self.category is _C.unverified and self.reason is _R.no_check


@dataclass(frozen=True)
class _Span:
    since: int
    label: ActivityLabel


class EvidenceLedger:
    def __init__(
        self, assignment_id: str, attempt: int, started_at: datetime, *, bracket_max_gap_s: float = 120.0
    ) -> None:
        self.assignment_id = assignment_id
        self.attempt = attempt
        self.started_at = started_at
        self._gap = bracket_max_gap_s
        self._runs: list[_Run] = []
        self._span: _Span | None = None
        self._last_close: int | None = None  # latest second that closed a span
        self._violations: list[int] = []  # recorded, not yet consumed
        self._violation_count = 0
        self.clock_unsynced = False

    # -- feeding ----------------------------------------------------------------------------

    def add_second(
        self, at: datetime, inp: LedgerInput, state: AssignmentState
    ) -> tuple[LedgerCategory, UnverifiedReason | None]:
        sec = _sec(at)
        violated = any(v <= sec for v in self._violations)
        self._violations = [v for v in self._violations if v > sec]
        category, reason = self._classify(inp, state, violated)
        self._append(category, reason, sec)
        if category in {_C.paused, _C.break_} or inp.posture in _CLOSING_POSTURES:
            self._close(sec)
        elif self._span is not None and sec - self._span.since > self._gap:
            self._span = None  # the next verdict can no longer bracket it
        return category, reason

    @staticmethod
    def _classify(
        inp: LedgerInput, state: AssignmentState, violated: bool
    ) -> tuple[LedgerCategory, UnverifiedReason | None]:
        if state is AssignmentState.PAUSED:
            return _C.paused, None
        if not inp.present or inp.on_break:
            return _C.break_, None
        # A present second no verdict covers yet: the first reason that applies.
        if violated:
            return _C.unverified, _R.lock_violation
        if inp.camera_moving:
            return _C.unverified, _R.camera_moving
        if inp.camera_dark:
            return _C.unverified, _R.camera_dark
        if inp.vision_available:
            if inp.chair_occupied is True and not inp.person_seen:
                return _C.unverified, _R.no_person_seen
            if inp.posture == "UNKNOWN":
                return _C.unverified, _R.model_unknown
        else:
            return _C.unverified, _R.sensors_stale
        return _C.unverified, _R.no_check

    def record_lock_violation(self, at: datetime) -> None:
        self._violations.append(_sec(at))
        self._violation_count += 1

    def record_verdict(self, v: Verdict) -> None:
        t = _sec(v.captured_at)
        span = self._span
        if span is not None:
            if t < span.since:
                return  # out of order: an older verdict never rewinds the open span
            if v.label is span.label and t - span.since <= self._gap:
                if v.label is ActivityLabel.UNCLEAR:
                    self._reclassify(span.since, t, _C.unverified, v.reason or _R.unclear)
                else:
                    self._reclassify(span.since, t, ACTIVITY_CATEGORY[v.label], None)
        closed_since = self._last_close is not None and self._last_close >= t
        self._span = None if closed_since else _Span(t, v.label)

    def add_offline(self, start: datetime, seconds: int) -> None:
        """Record ``seconds`` of downtime starting at ``start`` (a restart gap)."""
        if seconds < 1:
            return
        begin = _sec(start)
        self._runs.append(_Run(_C.offline, None, begin, seconds))
        self._close(begin + seconds)

    # -- reading ----------------------------------------------------------------------------

    def totals(self) -> LedgerTotals:
        seconds = dict.fromkeys(_C, 0)
        by_reason = dict.fromkeys(_R, 0)
        for run in self._runs:
            seconds[run.category] += run.seconds
            if run.reason is not None:
                by_reason[run.reason] += run.seconds
        return LedgerTotals(seconds=seconds, unverified_by_reason=by_reason)

    def runs(self) -> list[LedgerRun]:
        return [LedgerRun(category=r.category, reason=r.reason, start=_moment(r.start), seconds=r.seconds) for r in self._runs]

    def provisional_seconds(self) -> int:
        """Seconds of the open span still waiting for a bracketing verdict."""
        if self._span is None:
            return 0
        since = self._span.since
        total = 0
        for run in reversed(self._runs):
            if run.end <= since:
                break
            if run.is_no_check():
                total += run.end - max(run.start, since)
        return total

    def snapshot(self) -> LedgerSnapshot:
        span = self._span
        return LedgerSnapshot(
            assignment_id=self.assignment_id,
            attempt=self.attempt,
            started_at=self.started_at,
            runs=tuple(self.runs()),
            pending=None if span is None else {"since": _moment(span.since).isoformat(), "label": span.label.value},
            lock_violations=self._violation_count,
            clock_unsynced=self.clock_unsynced,
            unconsumed_violations=tuple(_moment(v) for v in self._violations),
        )

    @classmethod
    def restore(cls, s: LedgerSnapshot) -> EvidenceLedger:
        ledger = cls(s.assignment_id, s.attempt, s.started_at)
        ledger._runs = [_Run(r.category, r.reason, _sec(r.start), r.seconds) for r in s.runs]
        if s.pending is not None:
            since = datetime.fromisoformat(str(s.pending["since"]))
            ledger._span = _Span(_sec(since), ActivityLabel(str(s.pending["label"])))
        ledger._violations = [_sec(v) for v in s.unconsumed_violations]
        ledger._violation_count = s.lock_violations
        ledger.clock_unsynced = s.clock_unsynced
        return ledger

    # -- internals --------------------------------------------------------------------------

    def _close(self, sec: int) -> None:
        self._span = None
        self._last_close = sec

    def _append(self, category: LedgerCategory, reason: UnverifiedReason | None, sec: int) -> None:
        last = self._runs[-1] if self._runs else None
        if last is not None and (last.category, last.reason) == (category, reason) and last.end == sec:
            last.seconds += 1
        else:
            self._runs.append(_Run(category, reason, sec, 1))

    def _reclassify(self, lo: int, hi: int, category: LedgerCategory, reason: UnverifiedReason | None) -> None:
        """Turn the ``unverified/no_check`` seconds in ``[lo, hi)`` into ``category``/``reason``."""
        out: list[_Run] = []
        for run in self._runs:
            if not run.is_no_check() or run.end <= lo or run.start >= hi:
                out.append(run)
                continue
            if run.start < lo:
                out.append(_Run(run.category, run.reason, run.start, lo - run.start))
            start, end = max(run.start, lo), min(run.end, hi)
            out.append(_Run(category, reason, start, end - start))
            if run.end > hi:
                out.append(_Run(run.category, run.reason, hi, run.end - hi))
        merged: list[_Run] = []
        for run in out:
            prev = merged[-1] if merged else None
            if prev is not None and (prev.category, prev.reason) == (run.category, run.reason) and prev.end == run.start:
                prev.seconds += run.seconds
            else:
                merged.append(run)
        self._runs = merged
