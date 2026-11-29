"""Declarative warning rules evaluated by the engine on every step."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from .events import EventType
from .models import ScoreResult, SensorSnapshot, SessionRecord, Settings
from .study_score import POSTURE_POINTS


@dataclass(frozen=True)
class RuleContext:
    sensors: SensorSnapshot
    session: SessionRecord | None
    settings: Settings
    present: bool
    active: bool
    score: ScoreResult


@dataclass(frozen=True)
class WarningRule:
    key: EventType
    condition: Callable[[RuleContext], bool]
    duration_setting: str | None  # name of a float Settings field; None fires immediately
    message: str
    beeps: bool = True
    session_counter: Literal["slouch_events"] | None = None  # SessionRecord counter bumped when the rule fires
    requires_session: bool = False


def break_interval_seconds(settings: Settings, score: ScoreResult) -> float:
    """Break interval, shortened by 0.8 when adaptive reminders are on and the score is below 60."""
    total = score["total"]
    adaptation = 0.8 if settings.adaptive_reminders and total is not None and total < 60 else 1.0
    return settings.break_interval_minutes * 60 * adaptation


def is_noisy(sensors: SensorSnapshot, settings: Settings) -> bool:
    noise = sensors["noise_dbfs"]
    return noise is not None and noise >= settings.noise_warning_dbfs


def _bad_posture(ctx: RuleContext) -> bool:
    posture = ctx.sensors["posture"]
    return ctx.active and posture in POSTURE_POINTS and posture != "GOOD"


def _noise(ctx: RuleContext) -> bool:
    return ctx.active and is_noisy(ctx.sensors, ctx.settings)


def _break_due(ctx: RuleContext) -> bool:
    return (ctx.active and ctx.session is not None
            and ctx.session["continuous_sitting_seconds"] >= break_interval_seconds(ctx.settings, ctx.score))


def _eye_break_due(ctx: RuleContext) -> bool:
    return (ctx.active and ctx.session is not None
            and ctx.session["screen_seconds"] >= ctx.settings.eye_break_interval_minutes * 60)


WARNING_RULES: tuple[WarningRule, ...] = (
    WarningRule(EventType.POSTURE_WARNING, _bad_posture, "posture_warning_seconds",
                "Your posture has drifted. Reset your shoulders and sit comfortably upright.",
                session_counter="slouch_events"),
    WarningRule(EventType.NOISE_WARNING, _noise, "noise_warning_seconds",
                "Sustained noise may make studying less comfortable. Consider a quieter spot."),
    WarningRule(EventType.BREAK_REMINDER, _break_due, None,
                "Time for a short movement break. Stand up and stretch comfortably.", requires_session=True),
    WarningRule(EventType.EYE_BREAK_REMINDER, _eye_break_due, None,
                "Give your eyes a screen break. Look at something farther away for a moment.", requires_session=True),
)
