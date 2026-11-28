import json
import unittest

from backend.engine import FocusGuardEngine
from backend.events import EventType
from backend.models import Settings
from backend.rules import WARNING_RULES, break_interval_seconds
from backend.storage import Store
from tests.test_engine import observed_desk

LEGACY = {
    "SESSION_STARTED", "SESSION_ENDED", "SESSION_PAUSED", "SESSION_RESUMED", "BREAK_STARTED", "BREAK_FINISHED",
    "SETTINGS_UPDATED", "DEMO_SCENARIO", "MODE_CHANGED", "VISION_SOURCE_CHANGED", "VISION_INPUT_CHANGED",
    "VISION_OFFLINE", "VISION_ONLINE", "SUMMARY_CREATED", "POSTURE_WARNING", "NOISE_WARNING",
    "BREAK_REMINDER", "EYE_BREAK_REMINDER",
}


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
        low = {"total": 55}
        ok = {"total": 65}
        # type: ignore reason: the function reads only ["total"], so a partial score dict stands in for ScoreResult.
        self.assertEqual(break_interval_seconds(settings, low), 0.8 * 50 * 60)  # type: ignore[arg-type]
        self.assertEqual(break_interval_seconds(settings, ok), 50 * 60)  # type: ignore[arg-type]

    def test_rule_status_shape_unchanged(self):
        self.observe(2)
        rules = self.engine.state(self.now)["rules"]
        self.assertEqual([r["id"] for r in rules], [str(r.key) for r in WARNING_RULES])
        for rule in rules:
            self.assertEqual(set(rule), {"id", "active", "elapsed_seconds", "threshold_seconds", "cooldown_remaining_seconds"})


if __name__ == "__main__":
    unittest.main()
