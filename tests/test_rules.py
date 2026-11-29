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
    "VISION_OFFLINE", "VISION_ONLINE", "SUMMARY_CREATED", "POSTURE_WARNING", "NOISE_WARNING",
    "BREAK_REMINDER", "EYE_BREAK_REMINDER",
}


def score(total: float | None) -> ScoreResult:
    return {"version": 1, "total": total, "components": {}, "weights": {}, "contributions": {},
            "coverage_percent": 100.0, "minimum_coverage_percent": 60, "status": "ok"}


def snapshot() -> SensorSnapshot:
    return {"person_detected": True, "posture": "GOOD", "confidence": .95, "fps": 18.0, "vision_available": True,
            "lux_estimate": None, "temperature_c": 25.0, "humidity_percent": 50.0, "noise_dbfs": -55.0, "occupied": 1,
            "gyro_x": None, "gyro_y": None, "gyro_z": None}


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
        settings = Settings(posture_warning_seconds=7, noise_warning_seconds=4)
        self.assertEqual(rule_duration(settings, "posture_warning_seconds"), 7.0)
        self.assertEqual(rule_duration(settings, "noise_warning_seconds"), 4.0)
        self.assertEqual(rule_duration(settings, None), 0.0)
        self.assertIs(type(rule_duration(settings, "posture_warning_seconds")), float)
        self.assertEqual([rule_duration(settings, r.duration_setting) for r in WARNING_RULES], [7.0, 4.0, 0.0, 0.0])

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
        self.assertEqual({e.value for e in EventType}, LEGACY)

    def test_rule_table_contains_current_warnings(self):
        self.assertEqual([r.key for r in WARNING_RULES],
                         ["POSTURE_WARNING", "NOISE_WARNING", "BREAK_REMINDER", "EYE_BREAK_REMINDER"])
        self.assertTrue(WARNING_RULES[0].message.startswith("Your posture has drifted."))
        self.assertTrue(WARNING_RULES[1].message.startswith("Sustained noise"))
        self.assertTrue(WARNING_RULES[2].message.startswith("Time for a short movement break."))
        self.assertTrue(WARNING_RULES[3].message.startswith("Give your eyes a screen break."))
        self.assertEqual([r.requires_session for r in WARNING_RULES], [False, False, True, True])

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
