"""Time-weighted session summary and 4-part Study Condition Index (SCI)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
import math

from .models import (
    EnvironmentCoverage,
    EnvironmentSummary,
    MovementSummary,
    PostureRatios,
    PostureSummary,
    QualitySummary,
    SciSummary,
    SensorSnapshot,
    SessionRecord,
    SessionSummary,
    Settings,
    iso,
)

SUMMARY_SCHEMA_VERSION = 1
MICRO_SESSION_SECONDS = 60.0
NOISE_SPIKE_HYSTERESIS_DB = 3.0
HUMIDITY_MIN_PCT = 30.0
HUMIDITY_MAX_PCT = 70.0
TEMP_MIN_C = 18.0
GYRO_MOVE_START_DEG_S = 15.0
ACCEL_MOVE_START_G = 0.15
VALID_POSTURE_LABELS = ("GOOD", "SLOUCH", "LEAN_FORWARD", "LEAN_LEFT_RIGHT")


def _new_posture_seconds() -> dict[str, float]:
    return {label: 0.0 for label in VALID_POSTURE_LABELS}


def ratio(numerator: float, denominator: float, digits: int = 4) -> float | None:
    return round(numerator / denominator, digits) if denominator > 0 else None


def mean_or_none(integral: float, seconds: float) -> float | None:
    """A time-weighted mean to 0.1, or ``None`` when nothing was observed."""
    return round(integral / seconds, 1) if seconds > 0 else None


def noise_avg_dbfs(acc: SessionAccumulators) -> float | None:
    """The energy-averaged noise level in dBFS to 0.1, or ``None`` when no noise was observed."""
    if acc.noise_seconds > 0 and acc.noise_energy_integral > 0:
        return round(10.0 * math.log10(acc.noise_energy_integral / acc.noise_seconds), 1)
    return None


@dataclass
class SessionAccumulators:
    """Running time-weighted integrals for one study session."""

    temp_integral: float = 0.0
    temp_seconds: float = 0.0
    temp_in_band_seconds: float = 0.0

    humidity_integral: float = 0.0
    humidity_seconds: float = 0.0
    humidity_in_band_seconds: float = 0.0

    noise_energy_integral: float = 0.0
    noise_seconds: float = 0.0
    noise_in_band_seconds: float = 0.0
    noise_spike_count: int = 0
    noise_spike_active: bool = False

    posture_seconds: dict[str, float] = field(default_factory=_new_posture_seconds)
    no_person_seconds: float = 0.0
    unknown_seconds: float = 0.0

    within_bout_seconds: float = 0.0
    bout_motion_episodes: int = 0
    bout_movement_lost: bool = False

    in_heuristic_motion_episode: bool = False
    movement_episode_count: int = 0
    moving_seconds: float = 0.0
    gyro_sq_integral: float = 0.0
    gyro_sample_seconds: float = 0.0
    accel_sq_integral: float = 0.0
    accel_sample_seconds: float = 0.0
    imu_healthy_seconds: float = 0.0
    lost_movement_seconds: float = 0.0

    comparable_presence_seconds: float = 0.0
    disagreement_seconds: float = 0.0
    _comparable_at_last_activity: float = 0.0
    _disagreement_at_last_activity: float = 0.0

    def reset_bout(self) -> None:
        """Reset continuous sitting bout motion counters after a restorative break."""
        self.bout_motion_episodes = 0
        self.bout_movement_lost = False

    def on_absence_timeout(self) -> None:
        """Trim any post-activity empty timeout tail from presence quality metrics."""
        self.comparable_presence_seconds = self._comparable_at_last_activity
        self.disagreement_seconds = self._disagreement_at_last_activity

    def record_chair_motion_batch(
        self,
        *,
        started_episode: bool,
        duration_s: float,
        gyro_rms: float | None,
        accel_dyn_g: float | None,
    ) -> None:
        """Accumulate one chair-classified MovementBatch during active seated time."""
        if started_episode:
            self.movement_episode_count += 1
            self.bout_motion_episodes += 1
        duration = max(0.0, duration_s)
        if duration <= 0.0:
            return
        self.moving_seconds += duration
        if gyro_rms is not None:
            self.gyro_sq_integral += (gyro_rms * gyro_rms) * duration
            self.gyro_sample_seconds += duration
        if accel_dyn_g is not None:
            self.accel_sq_integral += (accel_dyn_g * accel_dyn_g) * duration
            self.accel_sample_seconds += duration

    def record_movement_loss(self, dropped_batches: int, batch_s: float) -> None:
        """Track lost chair movement batches for movement coverage and bout context."""
        if dropped_batches <= 0:
            return
        self.bout_movement_lost = True
        self.lost_movement_seconds += dropped_batches * max(0.0, batch_s)

    def account(
        self,
        dt: float,
        *,
        state: str,
        pause_reason: str | None,
        present: bool,
        sensors: SensorSnapshot,
        settings: Settings,
        ambiguous_people: bool,
        camera_moving: bool,
        prev_continuous_sitting: float,
        imu_available: bool,
        chair_batch_driven: bool,
    ) -> None:
        """Accumulate ``dt`` seconds of observed desk conditions and sensor quality."""
        if dt <= 0.0:
            return

        if state in {"ACTIVE", "PAUSED"} and pause_reason != "manual":
            confident_person = (
                sensors["person_detected"] is True
                and (sensors["confidence"] or 0.0) >= settings.confidence_min
                and not ambiguous_people
            )
            vision_comparable = (
                sensors["vision_available"] is True
                and not ambiguous_people
                and not camera_moving
                and (sensors["posture"] == "NO_PERSON" or confident_person)
            )
            disagree = False
            if sensors["occupied"] is not None and vision_comparable:
                self.comparable_presence_seconds += dt
                disagree = (
                    (sensors["occupied"] == 0 and confident_person)
                    or (sensors["occupied"] == 1 and sensors["posture"] == "NO_PERSON")
                )
                if disagree:
                    self.disagreement_seconds += dt
            if present or disagree:
                self._comparable_at_last_activity = self.comparable_presence_seconds
                self._disagreement_at_last_activity = self.disagreement_seconds

        if not (state == "ACTIVE" and present):
            self.noise_spike_active = False
            self.in_heuristic_motion_episode = False
            return

        bout_limit = settings.break_interval_minutes * 60.0
        within_bout = max(0.0, min(prev_continuous_sitting + dt, bout_limit) - prev_continuous_sitting)
        self.within_bout_seconds += within_bout

        temp = sensors["temperature_c"]
        if temp is not None:
            self.temp_integral += temp * dt
            self.temp_seconds += dt
            if TEMP_MIN_C <= temp <= settings.warm_warning_c:
                self.temp_in_band_seconds += dt

        humidity = sensors["humidity_percent"]
        if humidity is not None:
            self.humidity_integral += humidity * dt
            self.humidity_seconds += dt
            if HUMIDITY_MIN_PCT <= humidity <= HUMIDITY_MAX_PCT:
                self.humidity_in_band_seconds += dt

        noise = sensors["noise_dbfs"]
        if noise is not None:
            self.noise_energy_integral += dt * (10.0 ** (noise / 10.0))
            self.noise_seconds += dt
            if noise < settings.noise_warning_dbfs:
                self.noise_in_band_seconds += dt
            high = settings.noise_warning_dbfs
            low = high - NOISE_SPIKE_HYSTERESIS_DB
            if not self.noise_spike_active and noise >= high:
                self.noise_spike_count += 1
                self.noise_spike_active = True
            elif self.noise_spike_active and noise <= low:
                self.noise_spike_active = False

        posture = sensors["posture"]
        if posture in self.posture_seconds:
            self.posture_seconds[posture] += dt
        elif posture == "NO_PERSON":
            self.no_person_seconds += dt
        else:
            self.unknown_seconds += dt

        if sensors["occupied"] == 1 and imu_available:
            self.imu_healthy_seconds += dt

        if not chair_batch_driven:
            gx, gy, gz = sensors["gyro_x"], sensors["gyro_y"], sensors["gyro_z"]
            adyn = sensors["accel_dyn_g"]
            if sensors["occupied"] == 1 and gx is not None and gy is not None and gz is not None:
                gyro_sq = gx * gx + gy * gy + gz * gz
                gyro_mag = math.sqrt(gyro_sq)
                self.gyro_sq_integral += gyro_sq * dt
                self.gyro_sample_seconds += dt
                if adyn is not None:
                    self.accel_sq_integral += (adyn * adyn) * dt
                    self.accel_sample_seconds += dt
                moving_now = gyro_mag >= GYRO_MOVE_START_DEG_S or (
                    adyn is not None and adyn >= ACCEL_MOVE_START_G
                )
                if moving_now:
                    if not self.in_heuristic_motion_episode:
                        self.movement_episode_count += 1
                        self.bout_motion_episodes += 1
                        self.in_heuristic_motion_episode = True
                    self.moving_seconds += dt
                else:
                    self.in_heuristic_motion_episode = False
            else:
                self.in_heuristic_motion_episode = False


def resolve_window_end(session: SessionRecord, now: float) -> str:
    """Resolve the session window end, snapping absence timeouts to ``last_present_epoch``."""
    end_reason = session.get("end_reason")
    ended_at = session.get("ended_at")
    if end_reason == "absence_timeout":
        last_present = session.get("last_present_epoch")
        if last_present is not None:
            return iso(last_present)
        return ended_at or iso(now)
    return ended_at or iso(now)


def build_session_summary(
    session: SessionRecord,
    acc: SessionAccumulators,
    *,
    now: float,
    goal_minutes: float | None = None,
) -> SessionSummary:
    """Build the time-weighted structured summary and 4-part SCI for a session."""
    occupied_seconds = float(session.get("sitting_seconds", 0.0))
    camera_fallback_seconds = float(session.get("camera_fallback_seconds", 0.0))
    confirmed_break_seconds = float(session.get("confirmed_break_seconds", 0.0))
    longest_sitting_seconds = float(
        session.get("longest_sitting_seconds", session.get("continuous_sitting_seconds", 0.0))
    )
    reportable = occupied_seconds >= MICRO_SESSION_SECONDS

    env_coverage: EnvironmentCoverage = {
        "temperature": ratio(acc.temp_seconds, occupied_seconds),
        "humidity": ratio(acc.humidity_seconds, occupied_seconds),
        "noise": ratio(acc.noise_seconds, occupied_seconds),
    }
    environment: EnvironmentSummary = {
        "temperature_avg_c": mean_or_none(acc.temp_integral, acc.temp_seconds),
        "humidity_avg_pct": mean_or_none(acc.humidity_integral, acc.humidity_seconds),
        "noise_avg_dbfs": noise_avg_dbfs(acc),
        "noise_spike_count": acc.noise_spike_count,
        "coverage": env_coverage,
    }

    observed_posture_seconds = sum(acc.posture_seconds.values())
    ratios: PostureRatios = {
        "GOOD": ratio(acc.posture_seconds["GOOD"], observed_posture_seconds),
        "SLOUCH": ratio(acc.posture_seconds["SLOUCH"], observed_posture_seconds),
        "LEAN_FORWARD": ratio(acc.posture_seconds["LEAN_FORWARD"], observed_posture_seconds),
        "LEAN_LEFT_RIGHT": ratio(acc.posture_seconds["LEAN_LEFT_RIGHT"], observed_posture_seconds),
    }
    entropy: float | None = None
    if observed_posture_seconds > 0:
        h = 0.0
        for label in VALID_POSTURE_LABELS:
            p = acc.posture_seconds[label] / observed_posture_seconds
            if p > 0:
                h -= p * math.log2(p)
        entropy = round(h, 4)

    posture: PostureSummary = {
        "valid_coverage": ratio(observed_posture_seconds, occupied_seconds),
        "ratio": ratios,
        "posture_entropy": entropy,
        "no_person_seconds": round(acc.no_person_seconds, 1),
        "unknown_seconds": round(acc.unknown_seconds, 1),
    }

    healthy_after_loss = max(0.0, acc.imu_healthy_seconds - acc.lost_movement_seconds)
    movement_coverage = (
        round(min(1.0, healthy_after_loss / occupied_seconds), 4) if occupied_seconds > 0 else None
    )
    movement: MovementSummary = {
        "episode_count": acc.movement_episode_count,
        "moving_seconds": round(acc.moving_seconds, 1),
        "gyro_rms_deg_s": (
            round(math.sqrt(acc.gyro_sq_integral / acc.gyro_sample_seconds), 2)
            if acc.gyro_sample_seconds > 0
            else None
        ),
        "accel_dyn_rms_g": (
            round(math.sqrt(acc.accel_sq_integral / acc.accel_sample_seconds), 4)
            if acc.accel_sample_seconds > 0
            else None
        ),
        "coverage": movement_coverage,
    }

    quality: QualitySummary = {
        "sensor_disagreement_ratio": ratio(acc.disagreement_seconds, acc.comparable_presence_seconds),
    }

    env_ratios: list[float] = []
    if acc.temp_seconds > 0:
        env_ratios.append(acc.temp_in_band_seconds / acc.temp_seconds)
    if acc.humidity_seconds > 0:
        env_ratios.append(acc.humidity_in_band_seconds / acc.humidity_seconds)
    if acc.noise_seconds > 0:
        env_ratios.append(acc.noise_in_band_seconds / acc.noise_seconds)

    sci_env = round(sum(env_ratios) / len(env_ratios) * 100.0, 1) if env_ratios else None
    sci_ergo = (
        round(acc.posture_seconds["GOOD"] / observed_posture_seconds * 100.0, 1)
        if observed_posture_seconds > 0
        else None
    )
    sci_move = (
        round(min(100.0, acc.within_bout_seconds / occupied_seconds * 100.0), 1)
        if occupied_seconds > 0
        else None
    )
    sci_routine = (
        round(100.0 * min(1.0, (occupied_seconds / 60.0) / goal_minutes), 1)
        if goal_minutes is not None and goal_minutes > 0 and occupied_seconds > 0
        else None
    )
    sci_total = (
        round(0.30 * sci_env + 0.30 * sci_ergo + 0.20 * sci_move + 0.20 * sci_routine, 1)
        if sci_env is not None and sci_ergo is not None and sci_move is not None and sci_routine is not None
        else None
    )
    sci: SciSummary = {
        "environmental": sci_env,
        "ergonomic": sci_ergo,
        "movement_break": sci_move,
        "routine": sci_routine,
        "total": sci_total,
    }

    return {
        "schema_version": SUMMARY_SCHEMA_VERSION,
        "session_id": session["id"],
        "window_start": session["started_at"],
        "window_end": resolve_window_end(session, now),
        "mode": session["mode"],
        "vision_source": session.get("vision_source", "unknown"),
        "occupied_seconds": round(occupied_seconds, 1),
        "camera_fallback_seconds": round(camera_fallback_seconds, 1),
        "confirmed_break_seconds": round(confirmed_break_seconds, 1),
        "longest_sitting_seconds": round(longest_sitting_seconds, 1),
        "reportable": reportable,
        "environment": environment,
        "posture": posture,
        "movement": movement,
        "quality": quality,
        "sci": sci,
    }


def summary_from_legacy_record(session: SessionRecord, *, now: float | None = None) -> SessionSummary:
    """Return stored ``structured_summary`` or a safe null-preserving fallback for legacy rows."""
    existing = session.get("structured_summary")
    if existing is not None:
        return existing
    occupied_seconds = float(session.get("sitting_seconds", 0.0))
    observed_posture = float(session.get("observed_posture_seconds", 0.0))
    good_posture = float(session.get("good_posture_seconds", 0.0))
    temp_seconds = float(session.get("temperature_seconds", 0.0))
    temp_avg = session.get("average_temperature")
    if temp_avg is None and temp_seconds > 0:
        temp_avg = round(float(session.get("temperature_integral", 0.0)) / temp_seconds, 1)
    good_ratio = ratio(good_posture, observed_posture)
    sci_ergo = round(good_posture / observed_posture * 100.0, 1) if observed_posture > 0 else None
    ref_now = now if now is not None else float(session.get("started_epoch", 0.0))
    return {
        "schema_version": SUMMARY_SCHEMA_VERSION,
        "session_id": session["id"],
        "window_start": session["started_at"],
        "window_end": resolve_window_end(session, ref_now),
        "mode": session["mode"],
        "vision_source": session.get("vision_source", "unknown"),
        "occupied_seconds": round(occupied_seconds, 1),
        "camera_fallback_seconds": round(float(session.get("camera_fallback_seconds", 0.0)), 1),
        "confirmed_break_seconds": round(float(session.get("confirmed_break_seconds", 0.0)), 1),
        "longest_sitting_seconds": round(
            float(session.get("longest_sitting_seconds", session.get("continuous_sitting_seconds", 0.0))),
            1,
        ),
        "reportable": bool(session.get("reportable", occupied_seconds >= MICRO_SESSION_SECONDS)),
        "environment": {
            "temperature_avg_c": temp_avg,
            "humidity_avg_pct": None,
            "noise_avg_dbfs": None,
            "noise_spike_count": 0,
            "coverage": {
                "temperature": ratio(temp_seconds, occupied_seconds),
                "humidity": None,
                "noise": None,
            },
        },
        "posture": {
            "valid_coverage": ratio(observed_posture, occupied_seconds),
            "ratio": {
                "GOOD": good_ratio,
                "SLOUCH": None,
                "LEAN_FORWARD": None,
                "LEAN_LEFT_RIGHT": None,
            },
            "posture_entropy": None,
            "no_person_seconds": 0.0,
            "unknown_seconds": 0.0,
        },
        "movement": {
            "episode_count": 0,
            "moving_seconds": 0.0,
            "gyro_rms_deg_s": None,
            "accel_dyn_rms_g": None,
            "coverage": None,
        },
        "quality": {
            "sensor_disagreement_ratio": None,
        },
        "sci": {
            "environmental": None,
            "ergonomic": sci_ergo,
            "movement_break": None,
            "routine": None,
            "total": None,
        },
    }


def filter_reportable_sessions(sessions: Sequence[SessionRecord]) -> list[SessionRecord]:
    """Return only sessions meeting the >= 60 s micro-session threshold."""
    return [
        session
        for session in sessions
        if session.get("reportable", session.get("sitting_seconds", 0.0) >= MICRO_SESSION_SECONDS)
    ]


def shared_session_payload(
    session: SessionRecord,
    *,
    thing_id: str,
    consent_version: int,
    config_version: int = 1,
) -> dict[str, object] | None:
    """Build the §10 allowlisted cloud summary payload, or None for micro-sessions (< 60 s)."""
    summary = summary_from_legacy_record(session)
    if not summary["reportable"]:
        return None
    session_id = summary["session_id"]
    return {
        "schema_version": SUMMARY_SCHEMA_VERSION,
        "event_id": f"{thing_id}-session-{session_id}-v{SUMMARY_SCHEMA_VERSION}",
        "thing_id": thing_id,
        "session_id": session_id,
        "consent_version": consent_version,
        "event_type": "session_summary",
        "window_start": summary["window_start"],
        "window_end": summary["window_end"],
        "source": summary["mode"],
        "occupied_seconds": summary["occupied_seconds"],
        "camera_fallback_seconds": summary["camera_fallback_seconds"],
        "confirmed_break_seconds": summary["confirmed_break_seconds"],
        "longest_sitting_seconds": summary["longest_sitting_seconds"],
        "environment": summary["environment"],
        "posture": summary["posture"],
        "movement": summary["movement"],
        "quality": summary["quality"],
        "sci": summary["sci"],
        "config_version": config_version,
    }
