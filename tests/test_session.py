"""Session lifecycle checks against SessionTracker alone, with no engine or wall clock."""

import unittest

from backend.core.outputs import EventContext, OutputBus
from backend.core.session import SessionTracker
from backend.models import EventRecord, SensorSnapshot, Settings, iso
from backend.storage import Store
from backend.study_score import calculate


def desk(*, posture: str = "GOOD", temperature: float | None = 25.0) -> SensorSnapshot:
    return {
        "person_detected": True, "posture": posture, "confidence": .95, "fps": 18.0, "vision_available": True,
        "lux_estimate": None, "temperature_c": temperature, "humidity_percent": 50.0, "noise_dbfs": -55.0,
        "occupied": 1, "gyro_x": None, "gyro_y": None, "gyro_z": None,
    }


class SessionTrackerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = Store(":memory:")
        self.settings = Settings(break_duration_seconds=5, occupancy_pause_seconds=3, occupancy_end_minutes=.5)
        self.bus = OutputBus(self.store, lambda: EventContext("hardware", "hardware_camera", "python_backend"))
        self.tracker = SessionTracker(self.store, self.bus.emit, lambda: self.settings)
        self.now = 1_000.0

    def tearDown(self) -> None:
        self.store.close()

    def start(self) -> None:
        self.tracker.start(self.now, mode="hardware", vision_source="hardware_camera", vision_input="python_backend")

    def account(self, seconds: float, *, present: bool = True, posture: str = "GOOD", noisy: bool = False) -> None:
        sensors = desk(posture=posture)
        score = calculate(sensors, self.settings.weights, self.settings.quiet_dbfs)
        self.now += seconds
        self.tracker.account(seconds, present=present, sensors=sensors, score=score, noisy=noisy)

    def events(self, event_type: str) -> list[EventRecord]:
        return [e for e in reversed(self.store.events(1000)) if e["event_type"] == event_type]

    def test_control_state_machine(self) -> None:
        for action in ("pause", "resume", "break", "finish_break"):
            with self.subTest(action=action, session=None), self.assertRaisesRegex(ValueError, "^No current session$"):
                self.tracker.control(action, self.now)
        with self.assertRaisesRegex(ValueError, "^No current session$"):
            self.tracker.end(self.now)
        self.start()
        with self.assertRaisesRegex(ValueError, "^A session already exists$"):
            self.start()
        with self.assertRaisesRegex(ValueError, "^Only a paused session can be resumed$"):
            self.tracker.control("resume", self.now)
        with self.assertRaisesRegex(ValueError, "^No break is in progress$"):
            self.tracker.control("finish_break", self.now)
        self.tracker.control("pause", self.now)
        session = self.tracker.session
        assert session is not None
        self.assertEqual((session["state"], session["pause_reason"]), ("PAUSED", "manual"))
        self.assertFalse(self.tracker.active)
        with self.assertRaisesRegex(ValueError, "^Only an active session can be paused$"):
            self.tracker.control("pause", self.now)
        with self.assertRaisesRegex(ValueError, "^Start a break from an active session$"):
            self.tracker.control("break", self.now)
        with self.assertRaisesRegex(ValueError, "^No break is in progress$"):
            self.tracker.control("finish_break", self.now)
        self.tracker.control("resume", self.now)
        self.assertEqual((session["state"], session["pause_reason"]), ("ACTIVE", None))
        self.assertTrue(self.tracker.active)
        self.tracker.control("break", self.now)
        self.assertEqual((session["state"], session["breaks"]), ("BREAK", 1))
        for action in ("pause", "resume", "break"):
            with self.subTest(action=action, state="BREAK"), self.assertRaises(ValueError):
                self.tracker.control(action, self.now)
        self.assertEqual(session["state"], "BREAK")
        ended = self.tracker.end(self.now)
        self.assertEqual((ended["state"], ended["end_reason"]), ("ENDED", "user"))
        self.assertIsNone(self.tracker.session)
        self.assertTrue(self.tracker.auto_suppressed)
        self.assertEqual([e["event_type"] for e in reversed(self.store.events(100))], [
            "SESSION_STARTED", "SESSION_PAUSED", "SESSION_RESUMED", "BREAK_STARTED", "SESSION_ENDED"])
        self.assertEqual(self.events("SESSION_ENDED")[0].get("session_id"), ended["id"])

    def test_finish_break_restorative_only_after_break_duration(self) -> None:
        self.start()
        self.account(10)
        session = self.tracker.session
        assert session is not None
        self.tracker.control("break", self.now)
        self.now += 2
        self.tracker.control("finish_break", self.now)
        self.assertEqual(session["state"], "ACTIVE")
        self.assertEqual(session["screen_seconds"], 0.0)
        self.assertEqual(session["continuous_sitting_seconds"], 10.0)
        self.tracker.control("break", self.now)
        self.now += 5
        self.tracker.control("finish_break", self.now)
        self.assertEqual(session["continuous_sitting_seconds"], 0.0)
        finished = self.events("BREAK_FINISHED")
        self.assertEqual([e.get("restorative") for e in finished], [False, True])
        self.assertEqual([e["message"] for e in finished], ["Break completed (2 seconds).", "Break completed (5 seconds)."])
        self.assertEqual(session["breaks"], 2)

    def test_follow_presence_pauses_then_ends(self) -> None:
        self.assertFalse(self.tracker.follow_presence(self.now, present=False, absent_for=60))
        self.assertIsNone(self.tracker.session)
        self.start()
        self.account(10)
        session = self.tracker.session
        assert session is not None
        self.assertFalse(self.tracker.follow_presence(self.now, present=False, absent_for=2))
        self.assertEqual(session["state"], "ACTIVE")
        self.assertFalse(self.tracker.follow_presence(self.now, present=False, absent_for=3))
        self.assertEqual((session["state"], session["pause_reason"]), ("PAUSED", "away"))
        self.assertEqual(session["continuous_sitting_seconds"], 10.0)
        self.assertFalse(self.tracker.follow_presence(self.now, present=True, absent_for=0))
        self.assertEqual((session["state"], session["pause_reason"]), ("ACTIVE", None))
        self.assertFalse(self.tracker.follow_presence(self.now, present=False, absent_for=5))
        self.assertEqual(session["state"], "PAUSED")
        self.assertEqual((session["continuous_sitting_seconds"], session["screen_seconds"]), (0.0, 0.0))
        # A manual pause is not resumed by presence.
        session["pause_reason"] = "manual"
        self.assertFalse(self.tracker.follow_presence(self.now, present=True, absent_for=0))
        self.assertEqual(session["state"], "PAUSED")
        session["pause_reason"] = "away"
        # The end threshold only reports; the caller ends the session.
        self.assertTrue(self.tracker.follow_presence(self.now, present=False, absent_for=30))
        self.assertIs(self.tracker.session, session)
        self.assertEqual(session["state"], "PAUSED")
        self.assertEqual([e["message"] for e in self.events("SESSION_PAUSED")], [
            "Desk unoccupied. Session paused automatically.", "Desk unoccupied. Session paused automatically."])
        self.assertEqual([e["message"] for e in self.events("SESSION_RESUMED")],
                         ["Welcome back. Session resumed automatically."])

    def test_recover_marks_open_sessions_backend_restart(self) -> None:
        states = ("ACTIVE", "PAUSED", "BREAK", "ENDED")
        ids: dict[str, str] = {}
        for state in states:
            self.start()
            session = self.tracker.session
            assert session is not None
            session["state"] = state
            self.tracker.persist(self.now)
            ids[state] = session["id"]
            self.tracker.session = None
            self.now += 1
        restart = self.now + 100
        SessionTracker(self.store, self.bus.emit, lambda: self.settings).recover(restart)
        for state in ("ACTIVE", "PAUSED", "BREAK"):
            saved = self.store.get_session(ids[state])
            assert saved is not None
            self.assertEqual((saved["state"], saved.get("end_reason"), saved.get("ended_at")),
                             ("ENDED", "backend_restart", iso(restart)))
        untouched = self.store.get_session(ids["ENDED"])
        assert untouched is not None
        self.assertNotIn("end_reason", untouched)

    def test_account_only_while_active_and_present(self) -> None:
        self.account(5)
        self.assertIsNone(self.tracker.session)
        self.start()
        session = self.tracker.session
        assert session is not None
        self.account(4, posture="SLOUCH", noisy=True)
        self.account(2, present=False)
        self.tracker.control("pause", self.now)
        self.account(3)
        self.assertEqual(session["elapsed_seconds"], 4.0)
        self.assertEqual((session["observed_posture_seconds"], session["good_posture_seconds"]), (4.0, 0.0))
        self.assertEqual(session["noise_warning_seconds"], 4.0)
        self.assertEqual((session["temperature_integral"], session["temperature_seconds"]), (100.0, 4.0))

    def test_persist_count_and_bump(self) -> None:
        self.tracker.count_sample()
        self.tracker.bump("slouch_events")
        self.tracker.persist(self.now)
        self.start()
        session = self.tracker.session
        assert session is not None
        self.account(10)
        self.tracker.count_sample()
        self.tracker.bump("slouch_events")
        self.tracker.persist(self.now + 2)
        saved = self.store.get_session(session["id"])
        assert saved is not None
        self.assertEqual((saved["sample_count"], saved["slouch_events"]), (1, 1))
        self.assertEqual((saved["duration_seconds"], saved.get("wall_seconds")), (10.0, 12.0))
        self.assertEqual((saved["good_posture_percent"], saved.get("average_temperature")), (100.0, 25.0))


if __name__ == "__main__":
    unittest.main()
