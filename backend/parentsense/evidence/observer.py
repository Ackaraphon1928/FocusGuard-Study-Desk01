"""Latch camera frames at event time and process them off the engine thread."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from queue import SimpleQueue
from threading import Thread, local
from uuid import uuid4

from pydantic import ValidationError

from parentsense_contracts.activity import Verdict
from parentsense_contracts.assignment import AssignmentState
from parentsense_contracts.evidence import EvidenceKind
from parentsense_contracts.family import EvidencePhotoRules
from parentsense_contracts.ledger import LedgerCategory

from ...engine import FocusGuardEngine
from ...models import EventRecord
from ...vision.service import DeskFrame
from ..activity.router import ActivityRouter, Enforcement
from ..activity.scheduler import CheckScheduler
from ..cloud.publishers import PublishContext, Publishers
from ..lifecycle import AssignmentManager
from ..store import AssignmentStore
from ..types import Transition
from .capture import EvidenceCapture, OFF_TASK, POSTURE

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Window:
    assignment_id: str
    attempt: int
    rules: EvidencePhotoRules


@dataclass(frozen=True)
class _Shot:
    window: _Window
    kind: EvidenceKind
    label: str
    at: datetime
    frame: DeskFrame
    episode: str


class _CheckFrame(local):
    shot: tuple[_Window, DeskFrame] | None = None


class EvidenceObserver:
    def __init__(
        self, capture: EvidenceCapture, assignments: AssignmentManager, store: AssignmentStore,
        *, rules: Callable[[], EvidencePhotoRules], desk: Callable[[], DeskFrame | None],
        capturing: Callable[[], bool], hardware: Callable[[], bool],
    ) -> None:
        self._capture = capture
        self._assignments = assignments
        self._store = store
        self._rules = rules
        self._desk = desk
        self._capturing = capturing
        self._hardware = hardware
        self._jobs: SimpleQueue[_Shot | _Window | None] = SimpleQueue()
        self._check = _CheckFrame()
        self._window: _Window | None = None
        self._snapshots: dict[str, EvidencePhotoRules] = {}
        self._posture_episode: str | None = None
        self._posture_label: str | None = None
        self._thread: Thread | None = None
        self._closed = False
        assignment = assignments.active()
        if assignment is not None:
            raw = store.get_kv(f"evidence_rules:{assignment.assignment_id}")
            try:
                snapshot = EvidencePhotoRules.model_validate_json(raw) if raw else EvidencePhotoRules()
            except ValidationError:
                snapshot = EvidencePhotoRules()
            self._snapshots[assignment.assignment_id] = snapshot
            if assignment.state is AssignmentState.ACTIVE:
                self._window = _Window(assignment.assignment_id, assignment.attempt, snapshot)

    def on_transition(self, transition: Transition) -> None:
        if transition.to_state is AssignmentState.ACTIVE:
            assignment_id = transition.assignment_id
            snapshot = self._snapshots.get(assignment_id)
            if snapshot is None:
                snapshot = self._rules() if transition.from_state is AssignmentState.SCHEDULED else EvidencePhotoRules()
                self._snapshots[assignment_id] = snapshot
                self._jobs.put(_Window(assignment_id, transition.attempt, snapshot))
            self._window = _Window(assignment_id, transition.attempt, snapshot)
            self._posture_episode = self._posture_label = None
        elif self._window is not None and transition.assignment_id == self._window.assignment_id:
            self._window = None

    def _eligible(self, kind: EvidenceKind) -> _Window | None:
        window = self._window
        if (
            self._closed or window is None or self._capturing()
            or not self._hardware() or not getattr(window.rules, kind.value)
        ):
            return None
        return window

    def check_frame(self) -> DeskFrame | None:
        window = self._eligible(EvidenceKind.off_task)
        frame = self._desk()
        self._check.shot = (window, frame) if window is not None and frame is not None else None
        return frame

    def confirm(self, verdict: Verdict) -> None:
        shot, self._check.shot = self._check.shot, None
        if shot is None or shot[0] is not self._eligible(EvidenceKind.off_task) or verdict.label not in OFF_TASK:
            return
        window, frame = shot
        ledger = self._assignments.ledger(window.assignment_id, window.attempt)
        if ledger is None:
            return
        second = verdict.captured_at.replace(microsecond=0)
        for run in reversed(ledger.runs()):
            if run.category is LedgerCategory.off_task and run.start + timedelta(seconds=run.seconds) == second:
                self._jobs.put(_Shot(
                    window, EvidenceKind.off_task, verdict.label.value, verdict.captured_at, frame, run.start.isoformat(),
                ))
                return

    def on_posture(self, posture: str | None) -> None:
        expected = "SLOUCH" if self._posture_label == "POSTURE_WARNING" else "LEAN_FORWARD"
        if posture != expected:
            self._posture_episode = self._posture_label = None

    def handle(self, event: EventRecord) -> None:
        label = event["event_type"]
        if label not in POSTURE or event["mode"] != "hardware":
            return
        window = self._eligible(EvidenceKind.posture)
        frame = self._desk() if window is not None else None
        if window is None or frame is None:
            return
        if self._posture_episode is None or self._posture_label != label:
            self._posture_episode, self._posture_label = uuid4().hex, label
        self._jobs.put(_Shot(
            window, EvidenceKind.posture, label, datetime.fromisoformat(event["timestamp"]), frame, self._posture_episode,
        ))

    def start(self) -> None:
        self._thread = Thread(target=self._run, name="parentsense-evidence", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while (job := self._jobs.get()) is not None:
            try:
                if isinstance(job, _Window):
                    self._store.set_kv(f"evidence_rules:{job.assignment_id}", job.rules.model_dump_json())
                else:
                    self._capture.capture(
                        job.window.assignment_id, job.window.attempt, job.kind, job.label,
                        job.at, job.frame.image, episode=job.episode,
                    )
            except (OSError, ValueError, ImportError) as exc:
                _log.warning("Evidence could not be saved (%s)", type(exc).__name__)

    def close(self) -> None:
        self._closed = True
        self._jobs.put(None)
        if self._thread is not None:
            self._thread.join()


class EvidenceActivityRouter(ActivityRouter):
    def __init__(
        self, observation: EvidenceObserver, *, engine: FocusGuardEngine, manager: AssignmentManager,
        publishers: Publishers | None, scheduler: CheckScheduler, enforcement: Enforcement,
        context: Callable[[], PublishContext],
    ) -> None:
        super().__init__(
            engine=engine, manager=manager, publishers=publishers, scheduler=scheduler,
            enforcement=enforcement, context=context,
        )
        self._observation = observation

    def on_verdict(self, v: Verdict, now: datetime) -> None:
        super().on_verdict(v, now)
        self._observation.confirm(v)
