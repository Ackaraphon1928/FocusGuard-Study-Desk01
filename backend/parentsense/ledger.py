"""The evidence ledger: every second of an assignment attempt gets one category (spec §6.3).

Reading of §6.3 decided by the plan ("bracketing"): a verdict at second ``t`` opens a pending span
``(since=t, label)``. The seconds after it are classified normally (present with nothing proving
the activity -> ``unverified/no_check``). When the next verdict arrives within ``bracket_max_gap_s``
with the same label, the span's ``unverified/no_check`` seconds are reclassified to the label's
category (``UNCLEAR`` -> ``unverified`` with the verdict's reason). Seconds with any other
unverified reason stay as they are. A break, paused or offline second, or a ``NO_PERSON`` /
``UNKNOWN`` posture, is a *closing second*: a span cannot bracket across one. ``SCREEN_WORK``
maps to ``screen`` and is never counted as verified.

Bracketing is decided in capture order, not arrival order (R24): ``add_second`` only records
closing seconds, and ``record_verdict`` checks them against the verdict's own timestamps. A
verdict that arrives late therefore brackets exactly as it would have on time.

The ledger never reads the clock: every method takes the time it needs. Seconds are keyed by the
floor of their timestamp; one ``add_second`` call adds one second. A verdict's ``captured_at``
maps to the floor of its second, so a verdict that arrives after the tick of the same second
still opens its span at that second.
"""

from __future__ import annotations

import logging
import math
from bisect import bisect_left
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from parentsense_contracts.activity import ACTIVITY_CATEGORY, ActivityLabel, Verdict
from parentsense_contracts.assignment import AssignmentState
from parentsense_contracts.ledger import LedgerCategory, LedgerRun, LedgerTotals, UnverifiedReason

from .activity.constants import VERDICT_FRESH
from .inputs import LedgerInput
from .types import LedgerSnapshot

__all__ = ["EvidenceLedger"]

_log = logging.getLogger(__name__)
_C = LedgerCategory
_R = UnverifiedReason
_CLOSING_POSTURES = frozenset({"NO_PERSON", "UNKNOWN"})


def _sec(moment: datetime) -> int:
    return math.floor(moment.timestamp())


def _last(interval: tuple[int, int]) -> int:
    return interval[1]


def _after(interval: tuple[int, int]) -> int:
    return interval[1] + 1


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
    reason: UnverifiedReason | None = None


def _brackets_with(a: ActivityLabel, b: ActivityLabel) -> bool:
    """Two consecutive verdicts bracket if identical or both on-task (WRITING <-> READING)."""
    if a is b:
        return True
    if a is ActivityLabel.UNCLEAR or b is ActivityLabel.UNCLEAR:
        return False
    return ACTIVITY_CATEGORY[a] is _C.on_task and ACTIVITY_CATEGORY[b] is _C.on_task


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
        # Closing seconds as sorted, disjoint, non-adjacent inclusive intervals (first, last),
        # so a long stretch is one entry. Intervals ending before the open span's start are dropped.
        self._closes: list[tuple[int, int]] = []
        self._horizon: int | None = None  # newest second the ledger knows about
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
        self._horizon = sec if self._horizon is None else max(self._horizon, sec)
        if category in {_C.paused, _C.break_} or reason is _R.chair_unavailable or inp.posture in _CLOSING_POSTURES:
            self._mark_close(sec, sec)
        return category, reason

    @staticmethod
    def _classify(
        inp: LedgerInput, state: AssignmentState, violated: bool
    ) -> tuple[LedgerCategory, UnverifiedReason | None]:
        if state is AssignmentState.PAUSED:
            return _C.paused, None
        if inp.on_break:
            return _C.break_, None
        if not inp.present:
            # The chair says nobody sits but the camera sees a person: they disagree, so the second
            # is unverified (not a break), though it still closes any bracketing span.
            if inp.seat_vacant and inp.person_seen:
                return _C.unverified, _R.chair_unavailable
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

    @property
    def horizon(self) -> datetime | None:
        """The newest second the ledger knows about (a fed second or the end of an offline gap)."""
        return None if self._horizon is None else _moment(self._horizon)

    @property
    def lock_violations(self) -> int:
        return self._violation_count

    def record_lock_violation(self, at: datetime) -> None:
        self._violations.append(_sec(at))
        self.count_lock_violation()

    def count_lock_violation(self) -> None:
        """Count a violation that classifies no second (the ledger is not fed, e.g. in HANDIN_PENDING)."""
        self._violation_count += 1

    def record_verdict(self, v: Verdict) -> None:
        t = _sec(v.captured_at)
        span = self._span
        if span is not None:
            if t < span.since:
                _log.debug("verdict %s captured before the open span: not used for bracketing", v.check_id)
                return
            if _brackets_with(span.label, v.label) and t - span.since <= self._gap and not self._closed_in(span.since, t):
                if v.label is ActivityLabel.UNCLEAR:
                    self._reclassify(span.since, t, _C.unverified, v.reason or _R.unclear)
                else:
                    self._reclassify(span.since, t, ACTIVITY_CATEGORY[v.label], None)
        # The new span opens at t unless a closing second already lies in [t, newest second].
        # A verdict beyond the newest second opens its span at t; seconds added later in the
        # gap before t fall outside any span and stay no_check (accepted edge case).
        dead = self._horizon is not None and self._closed_in(t, self._horizon + 1)
        span_reason = v.reason if v.label is ActivityLabel.UNCLEAR else None
        self._span = None if dead else _Span(t, v.label, span_reason)
        if self._span is not None:
            del self._closes[: bisect_left(self._closes, t, key=_last)]
        else:
            self._trim_closes()

    def add_offline(self, start: datetime, seconds: int) -> None:
        """Record ``seconds`` of downtime starting at ``start`` (a restart gap)."""
        if seconds < 1:
            return
        begin = _sec(start)
        self._runs.append(_Run(_C.offline, None, begin, seconds))
        end = begin + seconds - 1
        self._horizon = end if self._horizon is None else max(self._horizon, end)
        self._mark_close(begin, end)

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

    def live_status_at(
        self, now: datetime, *, fresh_window: timedelta = VERDICT_FRESH
    ) -> tuple[LedgerCategory, UnverifiedReason | None, datetime] | None:
        if not self._runs:
            return None
        last = self._runs[-1]
        if last.is_no_check() and self._span is not None:
            now_sec = _sec(now)
            if 0 <= now_sec - self._span.since <= fresh_window.total_seconds() and not self._closed_in(
                self._span.since, now_sec + 1
            ):
                cat, reason = (
                    (_C.unverified, self._span.reason or _R.unclear)
                    if self._span.label is ActivityLabel.UNCLEAR
                    else (ACTIVITY_CATEGORY[self._span.label], None)
                )
                since = (
                    _moment(self._runs[-2].start)
                    if len(self._runs) >= 2
                    and self._runs[-2].category is cat
                    and self._runs[-2].reason == reason
                    and self._runs[-2].end == last.start
                    else _moment(self._span.since)
                )
                return (cat, reason, since)
        return (last.category, last.reason, _moment(last.start))

    def provisional_seconds(self) -> int:
        """Seconds of the open span still waiting for a bracketing verdict."""
        if self._span is None or self._horizon is None:
            return 0
        since = self._span.since
        if self._horizon - since > self._gap:
            return 0  # no verdict captured from now on can bracket it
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
            pending=None
            if span is None
            else {
                "since": _moment(span.since).isoformat(),
                "label": span.label.value,
                "reason": None if span.reason is None else span.reason.value,
            },
            lock_violations=self._violation_count,
            clock_unsynced=self.clock_unsynced,
            unconsumed_violations=tuple(_moment(v) for v in self._violations),
            closing_intervals=tuple((_moment(a), _moment(b)) for a, b in self._closes),
            bracket_max_gap_s=self._gap,
            horizon=self.horizon,
        )

    @classmethod
    def restore(cls, s: LedgerSnapshot) -> EvidenceLedger:
        ledger = cls(s.assignment_id, s.attempt, s.started_at, bracket_max_gap_s=s.bracket_max_gap_s)
        ledger._runs = [_Run(r.category, r.reason, _sec(r.start), r.seconds) for r in s.runs]
        # Checkpoints made before the horizon was stored fall back to the end of the last run.
        known = [_sec(s.horizon)] if s.horizon is not None else []
        ledger._horizon = max([r.end - 1 for r in ledger._runs] + known, default=None)
        if s.pending is not None:  # first: with no span open only the newest interval is kept
            since = datetime.fromisoformat(str(s.pending["since"]))
            raw_reason = s.pending.get("reason")
            reason = None if raw_reason is None else UnverifiedReason(str(raw_reason))
            ledger._span = _Span(_sec(since), ActivityLabel(str(s.pending["label"])), reason)
        for first, last in s.closing_intervals:
            ledger._mark_close(_sec(first), _sec(last))
        ledger._violations = [_sec(v) for v in s.unconsumed_violations]
        ledger._violation_count = s.lock_violations
        ledger.clock_unsynced = s.clock_unsynced
        return ledger

    # -- internals --------------------------------------------------------------------------

    def _mark_close(self, first: int, last: int) -> None:
        """Add the closing seconds ``first..last`` (inclusive), merging touching intervals."""
        if self._span is not None and last < self._span.since:
            return  # cannot affect any bracket the open span could still make
        i = bisect_left(self._closes, first, key=_after)  # first interval reaching `first`
        j = i
        while j < len(self._closes) and self._closes[j][0] <= last + 1:
            first, last = min(first, self._closes[j][0]), max(last, self._closes[j][1])
            j += 1
        self._closes[i:j] = [(first, last)]
        if self._span is None:
            self._trim_closes()

    def _trim_closes(self) -> None:
        """With no span open only the newest interval can matter: ``record_verdict`` asks whether a
        closing second lies in ``[t, horizon]``, which depends on the largest end alone."""
        del self._closes[:-1]

    def _closed_in(self, lo: int, hi: int) -> bool:
        """Is there a closing second in ``[lo, hi)``?"""
        i = bisect_left(self._closes, lo, key=_last)
        return i < len(self._closes) and self._closes[i][0] < hi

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
