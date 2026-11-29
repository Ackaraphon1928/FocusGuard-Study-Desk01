import unittest

from backend.vision.tracker import PanTracker, TrackerConfig, TrackerOutput


class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.t = PanTracker()

    def test_centered_subject_brakes_then_releases_once(self):
        o = self.t.update(0.0, 0.0)
        self.assertEqual((o.state, o.action, o.camera_moving), ("CENTERED", "brake", False))
        self.assertEqual(self.t.update(0.0, 0.2).action, "none")
        self.assertEqual(self.t.update(0.0, 0.5).action, "release")
        self.assertEqual(self.t.update(0.0, 0.6).action, "none")
        self.assertEqual(self.t.update(0.0, 5.0).action, "none")

    def test_far_right_subject_pulses_positive_at_max_speed(self):
        o = self.t.update(1.0, 0.0)
        self.assertEqual((o.state, o.action, o.camera_moving), ("TRACKING", "pulse", True))
        self.assertAlmostEqual(o.speed, 0.08)
        self.assertAlmostEqual(o.seconds, 0.25)

    def test_same_direction_renews_and_slows_with_filtered_error(self):
        self.t.update(1.0, 0.0)
        o = self.t.update(0.5, 0.18)
        self.assertEqual((o.state, o.action, o.camera_moving), ("TRACKING", "pulse", True))
        self.assertAlmostEqual(o.error, 0.675)
        self.assertGreater(o.speed, 0.04)
        self.assertLess(o.speed, 0.08)
        o2 = self.t.update(0.12, 0.36)
        self.assertEqual(o2.action, "pulse")
        self.assertGreater(o2.speed, 0.04)
        self.assertLess(o2.speed, o.speed)
        self.assertAlmostEqual(o2.seconds, 0.25)

    def test_configured_min_speed_applies_to_both_directions(self):
        for sign in (-1, 1):
            t = PanTracker(TrackerConfig(min_speed=0.06))
            o = t.update(sign * 0.15, 0.0)
            self.assertAlmostEqual(o.speed, sign * (0.06 + 0.02 * 0.05 / 0.9))

    def test_invert_flips_direction(self):
        t = PanTracker(TrackerConfig(invert=True))
        self.assertAlmostEqual(t.update(1.0, 0.0).speed, -0.08)
        t = PanTracker(TrackerConfig(invert=True))
        self.assertAlmostEqual(t.update(-1.0, 0.0).speed, 0.08)

    def test_error_is_clipped(self):
        o = self.t.update(5.0, 0.0)
        self.assertAlmostEqual(o.error, 1.0)
        self.assertAlmostEqual(o.speed, 0.08)
        t = PanTracker()
        self.assertAlmostEqual(t.update(-3.0, 0.0).error, -1.0)

    def test_reversal_brakes_then_waits_for_settled_pose(self):
        self.t.update(1.0, 0.0)
        o = self.t.update(-0.2, 0.05)  # filtered error still points right
        self.assertEqual((o.state, o.action, o.camera_moving), ("SETTLING", "brake", True))
        for error, now in ((1.0, 0.08), (None, 0.16)):
            o = self.t.update(error, now)
            self.assertEqual((o.state, o.action, o.camera_moving), ("SETTLING", "none", True))
        o = self.t.update(-0.5, 0.18)
        self.assertEqual(o.action, "pulse")
        self.assertAlmostEqual(o.error, -0.5)
        self.assertLess(o.speed, 0)

    def test_missing_subject_brakes_on_the_first_missing_pose(self):
        self.t.update(1.0, 0.0)
        o = self.t.update(None, 0.1)
        self.assertEqual((o.state, o.action, o.camera_moving), ("SETTLING", "brake", True))
        o = self.t.update(None, 0.23)
        self.assertEqual((o.state, o.camera_moving), ("LOST", False))

    def test_late_pose_cannot_renew_expired_motion(self):
        self.t.update(1.0, 0.0)
        o = self.t.update(1.0, 0.25)
        self.assertEqual((o.state, o.action, o.camera_moving), ("SETTLING", "brake", True))
        self.assertEqual(self.t.update(1.0, 0.3).action, "none")
        self.assertEqual(self.t.update(1.0, 0.38).action, "pulse")

    def test_hysteresis_keeps_moving_between_stop_and_start(self):
        self.t.update(1.0, 0.0)
        o = self.t.update(0.12, 0.1)
        self.assertEqual(o.action, "pulse")
        t = PanTracker()
        t.update(0.0, 0.0)
        o = t.update(0.12, 0.1)
        self.assertEqual((o.state, o.action), ("CENTERED", "none"))

    def test_entering_stop_deadzone_brakes_and_releases_after_hold(self):
        self.t.update(1.0, 0.0)
        o = self.t.update(0.0, 0.1)
        self.assertEqual((o.state, o.action, o.camera_moving), ("SETTLING", "brake", True))
        o = self.t.update(0.0, 0.23)
        self.assertEqual((o.state, o.action, o.camera_moving), ("CENTERED", "none", False))
        self.assertEqual(self.t.update(0.0, 0.6).action, "release")

    def test_lost_hold_then_idle_brake_release(self):
        self.assertEqual(TrackerOutput, type(self.t.update(0.0, 0.0)))
        o = self.t.update(None, 0.2)
        self.assertEqual((o.state, o.action, o.error), ("LOST", "none", None))
        o = self.t.update(None, 0.31)
        self.assertEqual((o.state, o.action), ("IDLE", "brake"))
        self.assertEqual(self.t.update(None, 0.5).action, "none")
        self.assertEqual(self.t.update(None, 0.81).action, "release")
        self.assertEqual(self.t.update(None, 1.0).action, "none")

    def test_fresh_idle_emits_none(self):
        o = self.t.update(None, 10.0)
        self.assertEqual((o.state, o.action), ("IDLE", "none"))
        self.assertEqual(self.t.update(None, 20.0).action, "none")

    def test_smoothing_resets_after_loss(self):
        self.t.update(0.0, 0.0)
        o = self.t.update(0.2, 0.1)
        self.assertAlmostEqual(o.error, 0.13)
        self.t.update(None, 0.2)
        o = self.t.update(0.14, 0.31)  # short loss keeps the filter history
        self.assertAlmostEqual(o.error, 0.65 * 0.14 + 0.35 * 0.13)
        o = self.t.update(0.8, 2.0)  # long gap, resets
        self.assertAlmostEqual(o.error, 0.8)

    def test_nan_error_is_no_subject(self):
        o = self.t.update(float("nan"), 0.0)
        self.assertEqual((o.state, o.action, o.error), ("IDLE", "none", None))

    def test_from_env_rejects_bad_speed(self):
        for bad in ("nan", "inf", "-inf", "0", "-0.1"):
            with self.assertRaisesRegex(ValueError, "SERVO_SPEED"):
                TrackerConfig.from_env({"SERVO_SPEED": bad})

    def test_from_env_caps_speed_at_full_pwm_range(self):
        self.assertEqual(TrackerConfig.from_env({"SERVO_SPEED": "1.1"}).speed, 1.0)

    def test_from_env_rejects_minimum_above_cap_or_nonpositive(self):
        for bad in ("0.11", "0", "nan"):
            with self.assertRaisesRegex(ValueError, "SERVO_MIN_SPEED"):
                TrackerConfig.from_env({"SERVO_SPEED": "0.1", "SERVO_MIN_SPEED": bad})

    def test_reset_returns_to_fresh_idle(self):
        self.t.update(0.0, 0.0)
        self.t.reset()
        self.assertEqual(self.t.update(None, 0.1).action, "none")
        o = self.t.update(0.2, 0.2)
        self.assertAlmostEqual(o.error, 0.2)  # no smoothing history
        self.t.reset()
        self.assertEqual(self.t.update(None, 5.0).state, "IDLE")

    def test_from_env_reads_overrides(self):
        c = TrackerConfig.from_env({"SERVO_INVERT": "1", "SERVO_SPEED": "0.1", "SERVO_MIN_SPEED": "0.05"})
        self.assertTrue(c.invert)
        self.assertAlmostEqual(c.speed, 0.1)
        self.assertEqual(c.min_speed, 0.05)
        self.assertEqual(TrackerConfig.from_env({}), TrackerConfig())
        self.assertTrue(TrackerConfig.from_env({"SERVO_INVERT": "On"}).invert)
        self.assertFalse(TrackerConfig.from_env({"SERVO_INVERT": "0"}).invert)
        self.assertFalse(hasattr(TrackerConfig(), "neutral_trim"))
        with self.assertRaisesRegex(ValueError, "SERVO_SPEED"):
            TrackerConfig.from_env({"SERVO_SPEED": "fast"})


if __name__ == "__main__":
    unittest.main()
