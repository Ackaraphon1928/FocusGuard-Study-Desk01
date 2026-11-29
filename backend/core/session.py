"""The study session: its lifecycle, state machine, accounting and persistence.

The tracker holds no lock and never reads the clock. The engine calls it under
its own lock and passes ``now``. Ending a session also clears rule timers and
recomputes the buzzer flag, and an ``absence_timeout`` end also clears the
occupancy label; the engine's ``_end_session`` does all of this around ``end``
and stays the only path that ends a session. ``follow_presence`` only reports
that the absence timeout was reached.
"""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from typing import Literal, TypeGuard, get_args
import uuid

from ..events import EventType
from ..models import Mode, ScoreResult, SensorSnapshot, SessionRecord, Settings, VisionInput, VisionSource, iso
from ..session_summary import SessionAccumulators, build_session_summary, resolve_window_end
from ..storage import Store
from ..study_score import POSTURE_POINTS, VERSION as SCORE_VERSION
from .outputs import EventEmitter

SessionAction = Literal["start", "pause", "resume", "end", "break", "finish_break"]
# The actions the tracker's state machine handles; start and end go through the
# engine, which supplies the mode and clears the other components.
SessionTransition = Literal["pause", "resume", "break", "finish_break"]
SESSION_ACTIONS: frozenset[str] = frozenset(get_args(SessionAction))


def is_session_action(action: str) -> TypeGuard[SessionAction]:
    return action in SESSION_ACTIONS


class SessionTracker:
    """The current session (or None) and whether auto-start is held off after an end."""

    def __init__(self, store: Store, emit: EventEmitter, settings: Callable[[], Settings]) -> None:
        self.store = store
        self._emit = emit
        self._settings = settings
        self.session: SessionRecord | None = None
        self._accumulators: SessionAccumulators | None = None
        self.auto_suppressed = False

    @property
    def active(self) -> bool:
        """A session exists and is ACTIVE; presence is the caller's to combine."""
        return self.session is not None and self.session["state"] == "ACTIVE"

    @property
    def bout_motion_episodes(self) -> int:
        return self._accumulators.bout_motion_episodes if self._accumulators is not None else 0

    @property
    def bout_movement_lost(self) -> bool:
        return self._accumulators.bout_movement_lost if self._accumulators is not None else False

    def record_chair_motion_batch(
        self,
        *,
        started_episode: bool,
        duration_s: float,
        gyro_rms: float | None,
        accel_dyn_g: float | None,
    ) -> None:
        """Forward one chair motion batch into the current session's accumulators."""
        if self._accumulators is not None:
            self._accumulators.record_chair_motion_batch(
                started_episode=started_episode,
                duration_s=duration_s,
                gyro_rms=gyro_rms,
                accel_dyn_g=accel_dyn_g,
            )

    def record_movement_loss(self, dropped_batches: int, batch_s: float) -> None:
        """Record lost chair movement batches in the current session's accumulators."""
        if self._accumulators is not None:
            self._accumulators.record_movement_loss(dropped_batches, batch_s)

    def recover(self, now: float) -> None:
        """End sessions a previous process left open."""
        # A process restart cannot reconstruct an uninterrupted sitting interval.
        for old in self.store.sessions():
            if old.get("state") in {"ACTIVE", "PAUSED", "BREAK"}:
                old["state"] = "ENDED"
                old["ended_at"] = iso(now)
                old["end_reason"] = "backend_restart"
                self.store.save_session(old, now)

    def start(
        self,
        now: float,
        *,
        mode: Mode,
        vision_source: VisionSource,
        vision_input: VisionInput | None,
        last_present_epoch: float | None = None,
    ) -> None:
        if self.session:
            raise ValueError("A session already exists")
        self.session = {
            "id": uuid.uuid4().hex[:12], "started_at": iso(now), "started_epoch": now, "state": "ACTIVE", "mode": mode,
            "vision_source": vision_source, "vision_input": vision_input,
            "elapsed_seconds": 0.0, "sitting_seconds": 0.0, "continuous_sitting_seconds": 0.0,
            "longest_sitting_seconds": 0.0, "screen_seconds": 0.0,
            "breaks": 0, "confirmed_break_seconds": 0.0, "camera_fallback_seconds": 0.0, "disagreement_seconds": 0.0,
            "good_posture_seconds": 0.0, "observed_posture_seconds": 0.0, "score_integral": 0.0,
            "score_seconds": 0.0, "good_posture_percent": None, "average_score": None, "slouch_events": 0,
            "noise_warning_seconds": 0.0, "temperature_integral": 0.0, "temperature_seconds": 0.0, "summary": None,
            "pause_reason": None, "sample_count": 0, "score_version": SCORE_VERSION, "score_coverage_integral": 0.0,
            "average_score_coverage_percent": None,
            "last_present_epoch": last_present_epoch,
            "last_present_at": iso(last_present_epoch) if last_present_epoch is not None else None,
            "reportable": False,
        }
        self._accumulators = SessionAccumulators()
        self.auto_suppressed = False
        self._emit(EventType.SESSION_STARTED, "Study session started.", now)

    def end(self, now: float, reason: str = "user") -> SessionRecord:
        """Mark the session ENDED, save it and hold off auto-start; returns the saved copy."""
        if not self.session:
            raise ValueError("No current session")
        self.session["state"] = "ENDED"
        self.session["ended_at"] = iso(now)
        self.session["end_reason"] = reason
        if reason == "absence_timeout" and self._accumulators is not None:
            self._accumulators.on_absence_timeout()
            self.session["disagreement_seconds"] = round(self._accumulators.disagreement_seconds, 4)
        self.session["window_end"] = resolve_window_end(self.session, now)
        self.persist(now)
        ended = deepcopy(self.session)
        self.session = None
        self._accumulators = None
        self.auto_suppressed = True
        self._emit(EventType.SESSION_ENDED, "Session saved. Your aggregate summary is ready.", now, session_id=ended["id"])
        return ended

    def control(self, action: SessionTransition, now: float) -> None:
        """Pause, resume, start or finish a break; an illegal transition raises ValueError."""
        session = self.session
        if not session:
            raise ValueError("No current session")
        if action == "pause":
            if session["state"] != "ACTIVE":
                raise ValueError("Only an active session can be paused")
            session["state"] = "PAUSED"
            session["pause_reason"] = "manual"
            self._emit(EventType.SESSION_PAUSED, "Session paused.", now)
        elif action == "resume":
            if session["state"] != "PAUSED":
                raise ValueError("Only a paused session can be resumed")
            session["state"] = "ACTIVE"
            session["pause_reason"] = None
            self._emit(EventType.SESSION_RESUMED, "Session resumed.", now)
        elif action == "break":
            if session["state"] != "ACTIVE":
                raise ValueError("Start a break from an active session")
            session["state"] = "BREAK"
            session["break_started"] = now
            session["breaks"] += 1
            self._emit(EventType.BREAK_STARTED, "Take a moment away from your screen.", now)
        else:
            if session["state"] != "BREAK":
                raise ValueError("No break is in progress")
            break_seconds = self._settings().break_duration_seconds
            actual = max(0.0, now - session.get("break_started", now))
            session["confirmed_break_seconds"] += actual
            session["state"] = "ACTIVE"
            session["pause_reason"] = None
            session["screen_seconds"] = 0.0
            if actual >= break_seconds:
                session["continuous_sitting_seconds"] = 0.0
                if self._accumulators is not None:
                    self._accumulators.reset_bout()
            self._emit(EventType.BREAK_FINISHED, f"Break completed ({round(actual)} seconds).", now,
                       restorative=actual >= break_seconds)

    def account(
        self,
        dt: float,
        *,
        present: bool,
        sensors: SensorSnapshot,
        score: ScoreResult,
        noisy: bool,
        ambiguous_people: bool = False,
        camera_moving: bool = False,
        imu_available: bool = False,
        chair_batch_driven: bool = False,
    ) -> None:
        """Add ``dt`` seconds of the previous tick's observed state to an ACTIVE, occupied session."""
        if not self.session:
            return
        s = self.session
        prev_continuous = s["continuous_sitting_seconds"]
        if s["state"] == "ACTIVE" and present:
            s["elapsed_seconds"] += dt
            s["sitting_seconds"] += dt
            s["continuous_sitting_seconds"] += dt
            s["longest_sitting_seconds"] = max(s["longest_sitting_seconds"], s["continuous_sitting_seconds"])
            s["screen_seconds"] += dt
            if sensors["occupied"] is None:
                s["camera_fallback_seconds"] += dt
            if score["total"] is not None:
                s["score_integral"] += score["total"] * dt
                s["score_coverage_integral"] += score["coverage_percent"] * dt
                s["score_seconds"] += dt
            if sensors["posture"] in POSTURE_POINTS:
                s["observed_posture_seconds"] += dt
                if sensors["posture"] == "GOOD":
                    s["good_posture_seconds"] += dt
            if noisy:
                s["noise_warning_seconds"] += dt
            temperature = sensors["temperature_c"]
            if temperature is not None:
                s["temperature_integral"] += temperature * dt
                s["temperature_seconds"] += dt
        if self._accumulators is not None:
            self._accumulators.account(
                dt,
                state=s["state"],
                pause_reason=s["pause_reason"],
                present=present,
                sensors=sensors,
                settings=self._settings(),
                ambiguous_people=ambiguous_people,
                camera_moving=camera_moving,
                prev_continuous_sitting=prev_continuous,
                imu_available=imu_available,
                chair_batch_driven=chair_batch_driven,
            )
            s["disagreement_seconds"] = round(self._accumulators.disagreement_seconds, 4)

    def follow_presence(self, now: float, *, present: bool, absent_for: float) -> bool:
        """Resume after ``away``, pause when away, and reset the break clocks after a long absence.

        Returns True when the absence reached ``occupancy_end_minutes``; the
        caller then ends the session (and the break reset is skipped).
        """
        session = self.session
        settings = self._settings()
        if present:
            if session:
                session["last_present_epoch"] = now
                session["last_present_at"] = iso(now)
            if session and session["state"] == "PAUSED" and session["pause_reason"] == "away":
                session["state"] = "ACTIVE"
                session["pause_reason"] = None
                if 0 < absent_for < settings.occupancy_end_minutes * 60:
                    session["confirmed_break_seconds"] += absent_for
                    if absent_for >= settings.break_duration_seconds:
                        session["breaks"] += 1
                        session["continuous_sitting_seconds"] = 0.0
                        session["screen_seconds"] = 0.0
                        if self._accumulators is not None:
                            self._accumulators.reset_bout()
                self._emit(EventType.SESSION_RESUMED, "Welcome back. Session resumed automatically.", now)
            return False
        if session and session["state"] == "ACTIVE" and absent_for >= settings.occupancy_pause_seconds:
            session["state"] = "PAUSED"
            session["pause_reason"] = "away"
            self._emit(EventType.SESSION_PAUSED, "Desk unoccupied. Session paused automatically.", now)
        if session and absent_for >= settings.occupancy_end_minutes * 60:
            return True
        if absent_for >= settings.break_duration_seconds and session:
            session["continuous_sitting_seconds"] = 0.0
            session["screen_seconds"] = 0.0
            if self._accumulators is not None:
                self._accumulators.reset_bout()
        return False

    def persist(self, now: float) -> None:
        """Refresh the derived aggregates and save the session, if there is one."""
        if not self.session:
            return
        s = self.session
        s["duration_seconds"] = round(s["elapsed_seconds"], 1)
        s["wall_seconds"] = max(0, now - s["started_epoch"])
        s["longest_sitting_seconds"] = max(s["longest_sitting_seconds"], s["continuous_sitting_seconds"])
        s["reportable"] = s["sitting_seconds"] >= 60.0
        s["good_posture_percent"] = round(s["good_posture_seconds"] / s["observed_posture_seconds"] * 100, 1) if s["observed_posture_seconds"] else None
        s["average_score"] = round(s["score_integral"] / s["score_seconds"], 1) if s["score_seconds"] else None
        s["average_score_coverage_percent"] = (
            round(s["score_coverage_integral"] / s["score_seconds"], 1) if s["score_seconds"] else None)
        s["average_temperature"] = round(s["temperature_integral"] / s["temperature_seconds"], 1) if s["temperature_seconds"] else None
        if self._accumulators is not None:
            s["disagreement_seconds"] = round(self._accumulators.disagreement_seconds, 4)
            s["structured_summary"] = build_session_summary(s, self._accumulators, now=now)
        self.store.save_session(deepcopy(s), s["started_epoch"])

    def count_sample(self) -> None:
        if self.session:
            self.session["sample_count"] += 1

    def bump(self, counter: Literal["slouch_events"]) -> None:
        """Count one warning firing in the session's aggregates."""
        if self.session:
            self.session[counter] += 1
