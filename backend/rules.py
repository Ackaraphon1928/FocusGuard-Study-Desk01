"""Declarative warning rules and their evaluator, run by the engine on every step.

``RuleEngine`` holds no lock and never reads the clock: the engine calls it
under its own lock and passes ``now``.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal

from .events import EventType
from .models import RuleStatus, ScoreResult, SensorSnapshot, SessionRecord, Settings


@dataclass(frozen=True)
class RuleContext:
    sensors: SensorSnapshot
    session: SessionRecord | None
    settings: Settings
    present: bool
    active: bool
    score: ScoreResult
    chair_motion_available: bool = False
    bout_motion_episodes: int = 0
    # A still-valid WRITING or READING verdict: bending over the desk is the work, not a posture fault.
    activity_fresh_on_paper: bool = False


DurationSetting = Literal[
    "posture_warning_seconds",
    "lean_warning_seconds",
    "noise_warning_seconds",
    "environment_warning_seconds",
]


def rule_duration(settings: Settings, name: DurationSetting | None) -> float:
    """Seconds a rule's condition must hold before it fires; None fires immediately."""
    match name:
        case None:
            return 0.0
        case "posture_warning_seconds":
            return float(settings.posture_warning_seconds)
        case "lean_warning_seconds":
            return float(settings.lean_warning_seconds)
        case "noise_warning_seconds":
            return float(settings.noise_warning_seconds)
        case "environment_warning_seconds":
            return float(settings.environment_warning_seconds)


@dataclass(frozen=True)
class WarningRule:
    key: EventType
    condition: Callable[[RuleContext], bool]
    duration_setting: DurationSetting | None  # None fires immediately
    message: str
    beeps: bool = True
    session_counter: Literal["slouch_events"] | None = None  # SessionRecord counter bumped when the rule fires
    requires_session: bool = False
    message_fn: Callable[[RuleContext], str] | None = field(default=None, repr=False, compare=False)

    def format_message(self, ctx: RuleContext) -> str:
        return self.message_fn(ctx) if self.message_fn is not None else self.message


def break_interval_seconds(settings: Settings, score: ScoreResult) -> float:
    """Break interval, shortened by 0.8 when adaptive reminders are on and the score is below 60."""
    total = score["total"]
    adaptation = 0.8 if settings.adaptive_reminders and total is not None and total < 60 else 1.0
    return settings.break_interval_minutes * 60 * adaptation


def is_noisy(sensors: SensorSnapshot, settings: Settings) -> bool:
    noise = sensors["noise_dbfs"]
    return noise is not None and noise >= settings.noise_warning_dbfs


def _slouch_posture(ctx: RuleContext) -> bool:
    return ctx.active and ctx.sensors["posture"] == "SLOUCH"


def _lean_posture(ctx: RuleContext) -> bool:
    return (ctx.active and ctx.sensors["posture"] in {"LEAN_FORWARD", "LEAN_LEFT_RIGHT"}
            and not ctx.activity_fresh_on_paper)


def _noise(ctx: RuleContext) -> bool:
    return ctx.active and is_noisy(ctx.sensors, ctx.settings)


def _warm(ctx: RuleContext) -> bool:
    temp = ctx.sensors["temperature_c"]
    return ctx.active and temp is not None and temp > ctx.settings.warm_warning_c


def _humidity(ctx: RuleContext) -> bool:
    humidity = ctx.sensors["humidity_percent"]
    return ctx.active and humidity is not None and (humidity < 30.0 or humidity > 70.0)


def _break_due(ctx: RuleContext) -> bool:
    return (ctx.active and ctx.session is not None
            and ctx.session["continuous_sitting_seconds"] >= break_interval_seconds(ctx.settings, ctx.score))


def _break_message(ctx: RuleContext) -> str:
    if ctx.chair_motion_available and ctx.bout_motion_episodes == 0:
        return "Time for a short movement break — you've been sitting still with no chair motion detected. Stand up and stretch comfortably."
    return "Time for a short movement break. Stand up and stretch comfortably."


def _eye_break_due(ctx: RuleContext) -> bool:
    return (ctx.active and ctx.session is not None
            and ctx.session["screen_seconds"] >= ctx.settings.eye_break_interval_minutes * 60)


WARNING_RULES: tuple[WarningRule, ...] = (
    WarningRule(EventType.POSTURE_WARNING, _slouch_posture, "posture_warning_seconds",
                "Your posture has drifted. Reset your shoulders and sit comfortably upright.",
                beeps=True, session_counter="slouch_events"),
    WarningRule(EventType.LEAN_WARNING, _lean_posture, "lean_warning_seconds",
                "You have been leaning for a while. Sit upright and re-center your posture.",
                beeps=False, session_counter=None),
    WarningRule(EventType.NOISE_WARNING, _noise, "noise_warning_seconds",
                "Sustained noise may make studying less comfortable. Consider a quieter spot.",
                beeps=True),
    WarningRule(EventType.WARM_WARNING, _warm, "environment_warning_seconds",
                "Desk temperature is warm. Consider ventilating or cooling your study space.",
                beeps=False),
    WarningRule(EventType.HUMIDITY_WARNING, _humidity, "environment_warning_seconds",
                "Desk humidity is outside the comfortable 30%-70% range.",
                beeps=False),
    WarningRule(EventType.BREAK_REMINDER, _break_due, None,
                "Time for a short movement break. Stand up and stretch comfortably.",
                beeps=True, requires_session=True, message_fn=_break_message),
    WarningRule(EventType.EYE_BREAK_REMINDER, _eye_break_due, None,
                "Give your eyes a screen break. Look at something farther away for a moment.",
                beeps=True, requires_session=True),
)


@dataclass(frozen=True)
class Firing:
    rule: WarningRule
    beep: bool


class RuleEngine:
    """Debounce and cooldown for each warning rule, its dashboard status and its counts.

    ``evaluate()`` checks every rule before the engine emits anything, so a rule's
    condition must not depend on an earlier firing in the same step. A firing's
    cooldown and count are recorded before its event is emitted.
    """

    def __init__(self, rules: Sequence[WarningRule] = WARNING_RULES) -> None:
        self.rules = tuple(rules)
        self.condition_since: dict[str, float] = {}
        self.last_warning: dict[str, float] = {}
        self.statuses: list[RuleStatus] = []
        self.warning_counts: dict[str, int] = {}

    def evaluate(self, ctx: RuleContext, now: float, *, has_session: bool) -> list[Firing]:
        """Evaluate every rule in order; session-only rules are skipped without a session."""
        self.statuses = []
        firings: list[Firing] = []
        cooldown = ctx.settings.warning_cooldown_seconds
        for rule in self.rules:
            if rule.requires_session and not has_session:
                continue
            key = rule.key
            condition = rule.condition(ctx)
            duration = rule_duration(ctx.settings, rule.duration_setting)
            if not condition:
                self.condition_since.pop(key, None)
                elapsed = 0.0
            else:
                elapsed = now - self.condition_since.setdefault(key, now)
            since_warning = now - self.last_warning.get(key, -1e20)
            self.statuses.append({
                "id": key, "active": bool(condition), "elapsed_seconds": round(elapsed, 1),
                "threshold_seconds": round(duration, 1),
                "cooldown_remaining_seconds": max(0, round(cooldown - since_warning, 1))})
            if not condition or elapsed < duration or since_warning < cooldown:
                continue
            self.last_warning[key] = now
            self.warning_counts[key] = self.warning_counts.get(key, 0) + 1
            firings.append(Firing(rule, rule.beeps and ctx.settings.buzzer_enabled and ctx.active))
        return firings

    def clear_timers(self) -> None:
        """Restart every debounce; cooldowns still hold."""
        self.condition_since.clear()

    def reset(self) -> None:
        """Forget debounces and cooldowns (a mode or vision change)."""
        self.condition_since.clear()
        self.last_warning.clear()

    def reset_counts(self) -> None:
        self.warning_counts = {}
