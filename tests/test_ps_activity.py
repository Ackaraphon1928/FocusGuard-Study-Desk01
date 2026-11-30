"""Activity verdicts in the engine, the router and the enforcement policy (spec v3 section 5)."""

import unittest

from backend.engine import ACTIVITY_SOURCE, FocusGuardEngine
from backend.events import EventType
from backend.storage import Store

from tests.test_engine import observed_desk

WRITING = {
    "activity": "WRITING", "activity_confidence": 0.9, "activity_tier": 3, "activity_check_id": "check-1",
    "phone_parked": False,
}


class EngineActivityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = Store(":memory:")
        self.now = 1_000.0
        self.engine = FocusGuardEngine(self.store, mode="hardware", now=self.now)
        self.engine.patch_settings({"lean_warning_seconds": 5, "warning_cooldown_seconds": 600}, self.now)
        self.addCleanup(self.store.close)

    def observe(self, seconds: int = 1, **changes: object) -> None:
        for _ in range(seconds):
            self.now += 1
            self.engine.step(self.now, observed_desk(**changes))

    def activity(self) -> str | None:
        return self.engine.state(self.now)["sensors"]["activity"]

    def verdict(self, activity: str = "WRITING", *, check_id: str = "check-1", captured: float | None = None):
        return self.engine.ingest_internal(
            ACTIVITY_SOURCE, {**WRITING, "activity": activity, "activity_check_id": check_id}, self.now,
            captured=self.now if captured is None else captured, valid_until=self.now + 120,
        )

    def lean_events(self) -> int:
        return sum(1 for e in self.store.events(100, mode="hardware") if e["event_type"] == EventType.LEAN_WARNING)

    def test_activity_lands_in_the_snapshot_and_expires(self) -> None:
        self.observe(2)
        self.assertTrue(self.verdict()["accepted"])
        self.observe()
        sensors = self.engine.state(self.now)["sensors"]
        self.assertEqual(
            (sensors["activity"], sensors["activity_tier"], sensors["activity_check_id"], sensors["phone_parked"]),
            ("WRITING", 3, "check-1", False),
        )
        self.observe(121)
        self.assertIsNone(self.activity())

    def test_a_posture_change_keeps_the_activity(self) -> None:
        self.observe(2)
        self.verdict()
        self.observe(1, posture="LEAN_FORWARD")
        self.observe(1, posture="SLOUCH")
        self.observe(1, posture="GOOD")
        self.assertEqual(self.activity(), "WRITING")

    def test_no_person_or_unknown_posture_clears_it(self) -> None:
        for change in ({"posture": "NO_PERSON", "person_detected": False}, {"confidence": 0.2}):
            with self.subTest(change=change):
                self.observe(2)
                self.verdict()
                self.observe()
                self.assertEqual(self.activity(), "WRITING")
                self.observe(1, **change)
                self.assertIsNone(self.activity())
                self.observe(2)

    def test_a_presence_change_clears_it(self) -> None:
        self.observe(2)
        self.verdict()
        self.observe(1, occupied=0)  # the chair says empty; the camera posture is still GOOD
        self.assertEqual(self.engine.state(self.now)["sensors"]["posture"], "GOOD")
        self.assertIsNone(self.activity())

    def test_a_verdict_captured_before_a_clear_is_ignored(self) -> None:
        self.observe(2)
        captured = self.now
        self.observe(1, occupied=0)  # the student left after the crop was taken
        ack = self.verdict(captured=captured)
        self.assertFalse(ack["accepted"])
        self.observe(1, occupied=1)
        self.assertIsNone(self.activity())

    def test_an_older_capture_is_ignored_without_an_error(self) -> None:
        self.observe(2)
        self.verdict("READING", check_id="newer", captured=self.now)
        ack = self.verdict("PHONE_IN_USE", check_id="older", captured=self.now - 30)
        self.assertFalse(ack["accepted"])
        self.assertEqual(self.engine.metrics["invalid_messages"], 0)
        self.observe()
        sensors = self.engine.state(self.now)["sensors"]
        self.assertEqual((sensors["activity"], sensors["activity_check_id"]), ("READING", "newer"))

    def test_fresh_writing_quiets_the_lean_hint(self) -> None:
        self.observe(1)
        self.observe(3)
        self.verdict("WRITING")
        self.observe(60, posture="LEAN_FORWARD")
        self.assertEqual(self.activity(), "WRITING")
        self.assertEqual(self.lean_events(), 0)

    def test_a_lean_without_a_fresh_verdict_warns(self) -> None:
        self.observe(1)
        self.observe(3)
        self.observe(60, posture="LEAN_FORWARD")
        self.assertEqual(self.lean_events(), 1)

    def test_other_activities_do_not_quiet_the_lean_hint(self) -> None:
        self.observe(1)
        self.observe(3)
        self.verdict("SCREEN_WORK")
        self.observe(60, posture="LEAN_FORWARD")
        self.assertEqual(self.lean_events(), 1)


if __name__ == "__main__":
    unittest.main()
