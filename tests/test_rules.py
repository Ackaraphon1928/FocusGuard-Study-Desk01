import json
import unittest

from backend.engine import FocusGuardEngine
from backend.events import EventType
from backend.models import ScoreResult, SensorSnapshot, Settings
from backend.rules import (
    WARNING_RULES,
    Firing,
    RuleContext,
    RuleEngine,
    WarningRule,
    break_interval_seconds,
    rule_duration,
)
from backend.storage import Store
from tests.test_engine import observed_desk

LEGACY = {
    "SESSION_STARTED", "SESSION_ENDED", "SESSION_PAUSED", "SESSION_RESUMED", "BREAK_STARTED", "BREAK_FINISHED",
    "SETTINGS_UPDATED", "DEMO_SCENARIO", "MODE_CHANGED", "VISION_SOURCE_CHANGED", "VISION_INPUT_CHANGED",
    "VISION_OFFLINE", "VISION_ONLINE", "SUMMARY_CREATED", "POSTURE_WARNING", "LEAN_WARNING", "NOISE_WARNING",
    "WARM_WARNING", "HUMIDITY_WARNING", "BREAK_REMINDER", "EYE_BREAK_REMINDER",
}
# Event types added after the legacy names; the rule table does not own them.
ADDED = {"ENFORCEMENT_ALERT", "GUARDIAN_NUDGE"}


def score(total: float | None) -> ScoreResult:
    return {"version": 1, "total": total, "components": {}, "weights": {}, "contributions": {},
            "coverage_percent": 100.0, "minimum_coverage_percent": 60, "status": "ok"}


def snapshot(**overrides: object) -> SensorSnapshot:
    base: SensorSnapshot = {
        "person_detected": True, "posture": "GOOD", "confidence": .95, "fps": 18.0, "vision_available": True,
        "lux_estimate": None, "temperature_c": 25.0, "humidity_percent": 50.0, "noise_dbfs": -55.0, "occupied": 1,
        "gyro_x": None, "gyro_y": None, "gyro_z": None,
        "accel_x": None, "accel_y": None, "accel_z": None, "accel_dyn_g": None,
    }
    base.update(overrides)  # type: ignore[typeddict-item]
    return base


def context(settings: Settings, *, active: bool = True) -> RuleContext:
    return RuleContext(snapshot(), None, settings, True, active, score(80.0))


ALWAYS = WarningRule(EventType.POSTURE_WARNING, lambda ctx: True, "posture_warning_seconds", "always")
SESSION_ONLY = WarningRule(EventType.BREAK_REMINDER, lambda ctx: True, None, "session only", requires_session=True)


class RuleEngineTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(posture_warning_seconds=3, warning_cooldown_seconds=10)
        self.ctx = context(self.settings)

    def run_seconds(self, engine, start, stop):
        """Evaluate once per second over [start, stop); return the times that fired."""
        fired = []
        for t in range(start, stop):
            if engine.evaluate(self.ctx, float(t), has_session=True):
                fired.append(t)
        return fired

    def test_rule_duration_maps_each_setting(self):
        settings = Settings(
            posture_warning_seconds=7,
            lean_warning_seconds=180,
            noise_warning_seconds=4,
            environment_warning_seconds=120,
        )
        self.assertEqual(rule_duration(settings, "posture_warning_seconds"), 7.0)
        self.assertEqual(rule_duration(settings, "lean_warning_seconds"), 180.0)
        self.assertEqual(rule_duration(settings, "noise_warning_seconds"), 4.0)
        self.assertEqual(rule_duration(settings, "environment_warning_seconds"), 120.0)
        self.assertEqual(rule_duration(settings, None), 0.0)
        self.assertIs(type(rule_duration(settings, "posture_warning_seconds")), float)
        self.assertEqual(
            [rule_duration(settings, r.duration_setting) for r in WARNING_RULES],
            [7.0, 180.0, 4.0, 120.0, 120.0, 0.0, 0.0],
        )

    def test_evaluate_debounces_then_respects_cooldown(self):
        engine = RuleEngine((ALWAYS,))
        for t in range(3):
            self.assertEqual(engine.evaluate(self.ctx, float(t), has_session=True), [])
        self.assertEqual(engine.statuses, [{"id": "POSTURE_WARNING", "active": True, "elapsed_seconds": 2.0,
                                            "threshold_seconds": 3.0, "cooldown_remaining_seconds": 0}])
        self.assertEqual(engine.evaluate(self.ctx, 3.0, has_session=True), [Firing(ALWAYS, True)])
        self.assertEqual(engine.last_warning, {"POSTURE_WARNING": 3.0})
        self.assertEqual(self.run_seconds(engine, 4, 13), [])
        self.assertEqual(engine.statuses[0]["cooldown_remaining_seconds"], 1.0)
        self.assertEqual(engine.evaluate(self.ctx, 13.0, has_session=True), [Firing(ALWAYS, True)])
        self.assertEqual(engine.warning_counts, {"POSTURE_WARNING": 2})
        engine.reset_counts()
        self.assertEqual(engine.warning_counts, {})
        # The beep needs the rule, the buzzer setting and an active session.
        quiet = RuleEngine((ALWAYS,))
        self.assertEqual(quiet.evaluate(context(self.settings, active=False), 0.0, has_session=True), [])
        self.assertEqual(quiet.evaluate(context(self.settings, active=False), 3.0, has_session=True),
                         [Firing(ALWAYS, False)])

    def test_requires_session_rules_skipped_without_session(self):
        engine = RuleEngine((SESSION_ONLY, ALWAYS))
        self.assertEqual(engine.evaluate(self.ctx, 0.0, has_session=False), [])
        self.assertEqual([s["id"] for s in engine.statuses], ["POSTURE_WARNING"])
        self.assertNotIn("BREAK_REMINDER", engine.last_warning)
        self.assertEqual(engine.evaluate(self.ctx, 1.0, has_session=True), [Firing(SESSION_ONLY, True)])
        self.assertEqual([s["id"] for s in engine.statuses], ["BREAK_REMINDER", "POSTURE_WARNING"])

    def test_clear_timers_keeps_cooldowns(self):
        engine = RuleEngine((ALWAYS,))
        self.assertEqual(self.run_seconds(engine, 0, 4), [3])
        engine.clear_timers()
        self.assertEqual(engine.condition_since, {})
        self.assertEqual(engine.last_warning, {"POSTURE_WARNING": 3.0})
        # Debounce restarts at 4 and is met at 7, but the cooldown from 3 holds until 13.
        self.assertEqual(self.run_seconds(engine, 4, 14), [13])
        # reset() also forgets the cooldown: the restarted debounce alone decides.
        engine.reset()
        self.assertEqual((engine.condition_since, engine.last_warning), ({}, {}))
        self.assertEqual(self.run_seconds(engine, 14, 18), [17])


class RuleTableTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.now = 1_000.0
        self.engine = FocusGuardEngine(self.store, mode="hardware", now=self.now)
        self.engine.patch_settings({"posture_warning_seconds": 3, "adaptive_reminders": False}, self.now)

    def tearDown(self):
        self.store.close()

    def observe(self, seconds, **changes):
        for _ in range(seconds):
            self.now += 1
            self.engine.step(self.now, observed_desk(**changes))

    def test_event_type_values_match_legacy_strings(self):
        self.assertEqual({e.value for e in EventType}, LEGACY | ADDED)

    def test_rule_table_contains_current_warnings(self):
        self.assertEqual(
            [r.key for r in WARNING_RULES],
            [
                "POSTURE_WARNING",
                "LEAN_WARNING",
                "NOISE_WARNING",
                "WARM_WARNING",
                "HUMIDITY_WARNING",
                "BREAK_REMINDER",
                "EYE_BREAK_REMINDER",
            ],
        )
        self.assertTrue(WARNING_RULES[0].message.startswith("Your posture has drifted."))
        self.assertTrue(WARNING_RULES[1].message.startswith("You have been leaning"))
        self.assertTrue(WARNING_RULES[2].message.startswith("Sustained noise"))
        self.assertTrue(WARNING_RULES[3].message.startswith("Desk temperature is warm."))
        self.assertTrue(WARNING_RULES[4].message.startswith("Desk humidity is outside"))
        self.assertTrue(WARNING_RULES[5].message.startswith("Time for a short movement break."))
        self.assertTrue(WARNING_RULES[6].message.startswith("Give your eyes a screen break."))
        self.assertEqual([r.requires_session for r in WARNING_RULES], [False, False, False, False, False, True, True])
        self.assertEqual([r.beeps for r in WARNING_RULES], [True, False, True, False, False, True, True])

    def test_posture_warning_triggers_only_on_slouch_and_beeps(self):
        self.engine.patch_settings({"lean_warning_seconds": 3}, self.now)
        for lean in ("LEAN_FORWARD", "LEAN_LEFT_RIGHT"):
            self.engine.rule_engine.reset()
            self.observe(5, posture=lean)
            posture_events = [e for e in self.store.events(100) if e["event_type"] == "POSTURE_WARNING"]
            self.assertEqual(posture_events, [])
            self.assertEqual(self.engine.session["slouch_events"], 0)
        self.observe(4, posture="SLOUCH")
        posture_events = [e for e in self.store.events(100) if e["event_type"] == "POSTURE_WARNING"]
        self.assertEqual(len(posture_events), 1)
        self.assertTrue(posture_events[0]["beep"])
        self.assertEqual(self.engine.session["slouch_events"], 1)

    def test_lean_warning_is_silent_and_does_not_increment_slouch_events(self):
        self.engine.patch_settings({"lean_warning_seconds": 3, "warning_cooldown_seconds": 1}, self.now)
        for index, posture in enumerate(("LEAN_FORWARD", "LEAN_LEFT_RIGHT"), start=1):
            self.engine.rule_engine.reset()
            self.observe(3, posture=posture)
            self.assertEqual(len([e for e in self.store.events(100) if e["event_type"] == "LEAN_WARNING"]), index - 1)
            self.observe(1, posture=posture)
            lean_events = [e for e in self.store.events(100) if e["event_type"] == "LEAN_WARNING"]
            self.assertEqual(len(lean_events), index)
            self.assertFalse(lean_events[0]["beep"])
            self.assertEqual(self.engine.session["slouch_events"], 0)
            self.assertEqual([e for e in self.store.events(100) if e["event_type"] == "POSTURE_WARNING"], [])

    def test_warm_warning_threshold_and_silence(self):
        self.engine.patch_settings({"environment_warning_seconds": 3, "warm_warning_c": 30.0}, self.now)
        self.observe(5, temperature_c=30.0)
        self.assertEqual([e for e in self.store.events(100) if e["event_type"] == "WARM_WARNING"], [])
        self.observe(3, temperature_c=30.5)
        self.assertEqual([e for e in self.store.events(100) if e["event_type"] == "WARM_WARNING"], [])
        self.observe(1, temperature_c=30.5)
        warm_events = [e for e in self.store.events(100) if e["event_type"] == "WARM_WARNING"]
        self.assertEqual(len(warm_events), 1)
        self.assertFalse(warm_events[0]["beep"])

    def test_humidity_warning_bounds_and_silence(self):
        self.engine.patch_settings({"environment_warning_seconds": 3, "warning_cooldown_seconds": 1}, self.now)
        for boundary in (30.0, 70.0):
            self.engine.rule_engine.reset()
            self.observe(5, humidity_percent=boundary)
            self.assertEqual([e for e in self.store.events(100) if e["event_type"] == "HUMIDITY_WARNING"], [])
        self.observe(4, humidity_percent=29.9)
        low_events = [e for e in self.store.events(100) if e["event_type"] == "HUMIDITY_WARNING"]
        self.assertEqual(len(low_events), 1)
        self.assertFalse(low_events[0]["beep"])
        self.engine.rule_engine.reset()
        self.observe(4, humidity_percent=70.1)
        high_events = [e for e in self.store.events(100) if e["event_type"] == "HUMIDITY_WARNING"]
        self.assertEqual(len(high_events), 2)
        self.assertFalse(high_events[0]["beep"])

    def test_break_reminder_message_reflects_chair_motion_context(self):
        rule = next(r for r in WARNING_RULES if r.key == EventType.BREAK_REMINDER)
        settings = Settings()
        session = {"continuous_sitting_seconds": settings.break_interval_minutes * 60.0, "screen_seconds": 0.0}
        static_ctx = RuleContext(snapshot(), session, settings, True, True, score(80.0),
                                 chair_motion_available=True, bout_motion_episodes=0)
        moved_ctx = RuleContext(snapshot(), session, settings, True, True, score(80.0),
                                chair_motion_available=True, bout_motion_episodes=1)
        no_imu_ctx = RuleContext(snapshot(), session, settings, True, True, score(80.0),
                                 chair_motion_available=False, bout_motion_episodes=0)
        self.assertIn("sitting still with no chair motion detected", rule.format_message(static_ctx))
        self.assertNotIn("sitting still", rule.format_message(moved_ctx))
        self.assertNotIn("sitting still", rule.format_message(no_imu_ctx))

        engine = RuleEngine(WARNING_RULES)
        firings = engine.evaluate(static_ctx, 100.0, has_session=True)
        break_firings = [f for f in firings if f.rule.key == EventType.BREAK_REMINDER]
        self.assertEqual(len(break_firings), 1)

    def test_session_counter_incremented_from_rule(self):
        self.observe(8, posture="SLOUCH")
        self.assertEqual(self.engine.session["slouch_events"], 1)

    def test_events_serialise_as_plain_strings(self):
        self.observe(8, posture="SLOUCH")
        event = next(e for e in self.store.events(100) if e["event_type"] == "POSTURE_WARNING")
        self.assertIs(type(json.loads(json.dumps(event))["event_type"]), str)
        self.assertEqual(json.dumps(EventType.POSTURE_WARNING), '"POSTURE_WARNING"')

    def test_adaptive_break_interval(self):
        settings = Settings(adaptive_reminders=True, break_interval_minutes=50)
        self.assertEqual(break_interval_seconds(settings, score(55)), 0.8 * 50 * 60)
        self.assertEqual(break_interval_seconds(settings, score(65)), 50 * 60)
        self.assertEqual(break_interval_seconds(settings, score(None)), 50 * 60)

    def test_rule_status_shape_unchanged(self):
        self.observe(2)
        rules = self.engine.state(self.now)["rules"]
        self.assertEqual([r["id"] for r in rules], [str(r.key) for r in WARNING_RULES])
        for rule in rules:
            self.assertEqual(set(rule), {"id", "active", "elapsed_seconds", "threshold_seconds", "cooldown_remaining_seconds"})


if __name__ == "__main__":
    unittest.main()
