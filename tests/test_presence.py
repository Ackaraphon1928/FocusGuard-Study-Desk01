"""Presence fusion and occupancy bookkeeping checks, with no engine."""

from typing import Literal
import unittest

from backend.core.presence import PresenceTracker, fuse_presence
from backend.models import Scalar, SensorSnapshot, Settings, SourceObservation
from backend.study_score import calculate


def sensors(*, occupied: Literal[0, 1] | None = None, person: bool | None = True,
            confidence: float | None = .95) -> SensorSnapshot:
    return {
        "person_detected": person, "posture": "GOOD", "confidence": confidence, "fps": 18.0,
        "vision_available": True, "lux_estimate": None, "temperature_c": None, "humidity_percent": None,
        "noise_dbfs": None, "occupied": occupied, "gyro_x": None, "gyro_y": None, "gyro_z": None,
        "accel_x": None, "accel_y": None, "accel_z": None, "accel_dyn_g": None,
    }


def vision(**diagnostics: Scalar) -> SourceObservation:
    return SourceObservation(
        data={"person_detected": True, "posture": "GOOD", "confidence": .95, "vision_available": True},
        seen=1_000.0, captured=1_000.0, valid_until=None, diagnostics=dict(diagnostics))


class FusePresenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = Settings()

    def test_explicit_vacancy_vetoes_camera_person(self) -> None:
        self.assertFalse(fuse_presence(sensors(occupied=0), vision(), self.settings))

    def test_chair_occupancy_wins_without_camera_person(self) -> None:
        self.assertTrue(fuse_presence(sensors(occupied=1, person=False, confidence=None), None, self.settings))
        self.assertTrue(fuse_presence(sensors(occupied=1, person=None, confidence=None), vision(ambiguous_people=True), self.settings))

    def test_missing_chair_needs_confident_unambiguous_person(self) -> None:
        confident = sensors()
        self.assertTrue(fuse_presence(confident, vision(), self.settings))
        self.assertTrue(fuse_presence(confident, None, self.settings))
        low = sensors(confidence=self.settings.confidence_min - .01)
        self.assertFalse(fuse_presence(low, vision(), self.settings))
        self.assertTrue(fuse_presence(sensors(confidence=self.settings.confidence_min), vision(), self.settings))
        self.assertFalse(fuse_presence(confident, vision(ambiguous_people=True), self.settings))
        # Missing confidence is unknown, never a passing 0-threshold.
        self.assertFalse(fuse_presence(sensors(confidence=None), vision(), self.settings))
        self.assertFalse(fuse_presence(sensors(person=None), vision(), self.settings))


class PresenceTrackerTests(unittest.TestCase):
    def test_starts_empty(self) -> None:
        tracker = PresenceTracker()
        self.assertFalse(tracker.present)
        self.assertEqual(tracker.occupancy, "EMPTY")
        self.assertIsNone(tracker.absent_since)
        self.assertEqual(tracker.absent_for(50.0), 0.0)

    def test_absence_tracking(self) -> None:
        tracker = PresenceTracker()
        tracker.update(10.0, False, has_session=True)
        self.assertFalse(tracker.present)
        self.assertEqual(tracker.occupancy, "TEMPORARILY_AWAY")
        self.assertEqual(tracker.absent_since, 10.0)
        self.assertEqual(tracker.absent_for(25.0), 15.0)
        # Continued absence keeps the first absent moment.
        tracker.update(20.0, False, has_session=True)
        self.assertEqual(tracker.absent_since, 10.0)
        tracker.update(30.0, True, has_session=True)
        self.assertTrue(tracker.present)
        self.assertEqual(tracker.occupancy, "USER_PRESENT")
        self.assertIsNone(tracker.absent_since)
        self.assertEqual(tracker.absent_for(40.0), 0.0)

    def test_absent_without_session_is_empty(self) -> None:
        tracker = PresenceTracker()
        tracker.update(10.0, False, has_session=False)
        self.assertEqual(tracker.occupancy, "EMPTY")
        self.assertEqual(tracker.absent_since, 10.0)

    def test_session_closed_and_reset(self) -> None:
        tracker = PresenceTracker()
        tracker.update(10.0, False, has_session=True)
        tracker.session_closed()
        self.assertEqual(tracker.occupancy, "EMPTY")
        self.assertEqual(tracker.absent_since, 10.0)  # absence continues after the session ends
        tracker.update(20.0, True, has_session=False)
        tracker.reset()
        self.assertFalse(tracker.present)
        self.assertEqual(tracker.occupancy, "EMPTY")
        self.assertIsNone(tracker.absent_since)


class StudyScorePresenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = Settings()

    def _full_sensors(self, *, occupied: Literal[0, 1] | None = None) -> SensorSnapshot:
        return {
            **sensors(occupied=occupied),
            "temperature_c": 25.0,
            "humidity_percent": 50.0,
            "noise_dbfs": -55.0,
        }

    def test_camera_fallback_scores_when_occupied_none_and_present_true(self) -> None:
        result = calculate(self._full_sensors(occupied=None), self.settings.weights,
                           self.settings.quiet_dbfs, present=True)
        self.assertEqual(result["status"], "GOOD")
        self.assertEqual(result["total"], 100.0)
        self.assertEqual(result["coverage_percent"], 100.0)

    def test_unavailable_when_occupied_none_and_not_present(self) -> None:
        for present in (False, None):
            with self.subTest(present=present):
                result = calculate(self._full_sensors(occupied=None), self.settings.weights,
                                   self.settings.quiet_dbfs, present=present)
                self.assertEqual(result["status"], "UNAVAILABLE")
                self.assertIsNone(result["total"])
                self.assertEqual(result["coverage_percent"], 0.0)

    def test_empty_when_occupied_zero(self) -> None:
        result = calculate(self._full_sensors(occupied=0), self.settings.weights,
                           self.settings.quiet_dbfs, present=True)
        self.assertEqual(result["status"], "EMPTY")
        self.assertIsNone(result["total"])
        self.assertEqual(result["coverage_percent"], 0.0)


if __name__ == "__main__":
    unittest.main()
