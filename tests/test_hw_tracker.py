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

    def test_far_right_subject_pulses_positive_with_max_length(self):
        o = self.t.update(1.0, 0.0)
        self.assertEqual((o.state, o.action, o.camera_moving), ("TRACKING", "pulse", True))
        self.assertAlmostEqual(o.speed, 0.08)
        self.assertAlmostEqual(o.seconds, 0.085)

    def test_pulse_length_scales_between_min_and_max(self):
        self.assertAlmostEqual(self.t.update(0.15, 0.0).seconds, 0.04512, places=4)
        t2 = PanTracker()
        self.assertAlmostEqual(t2.update(0.55, 0.0).seconds, 0.055)
        t3 = PanTracker()
        o = t3.update(-1.0, 0.0)
        self.assertAlmostEqual(o.speed, -0.08)

    def test_invert_flips_direction(self):
        t = PanTracker(TrackerConfig(invert=True))
        self.assertAlmostEqual(t.update(1.0, 0.0).speed, -0.08)
        t = PanTracker(TrackerConfig(invert=True))
        self.assertAlmostEqual(t.update(-1.0, 0.0).speed, 0.08)

    def test_error_is_clipped(self):
        o = self.t.update(5.0, 0.0)
        self.assertAlmostEqual(o.error, 1.0)
        self.assertAlmostEqual(o.seconds, 0.085)
        t = PanTracker()
        self.assertAlmostEqual(t.update(-3.0, 0.0).error, -1.0)

    def test_settling_ignores_errors_until_settle_ends(self):
        self.t.update(1.0, 0.0)
        for now in (0.1, 0.2):
            o = self.t.update(-1.0, now)
            self.assertEqual((o.state, o.action, o.camera_moving), ("SETTLING", "none", True))
        o = self.t.update(1.0, 0.21)  # settle ends at 0.205
        self.assertEqual(o.action, "pulse")

    def test_slow_inference_does_not_make_a_moving_frame_usable(self):
        self.t.update(1.0, 0.0)
        o = self.t.update(1.0, 0.22, captured_at=0.05)
        self.assertEqual((o.state, o.action, o.camera_moving), ("SETTLING", "none", True))
        self.assertEqual(self.t.update(1.0, 0.24, captured_at=0.22).action, "pulse")

    def test_stale_pose_cannot_start_panning(self):
        self.assertEqual(self.t.update(1.0, 1.0, captured_at=0.75).action, "none")

    def test_settling_with_missing_subject_stays_settling(self):
        self.t.update(1.0, 0.0)
        o = self.t.update(None, 0.1)
        self.assertEqual((o.state, o.action, o.camera_moving, o.error), ("SETTLING", "none", True, None))

    def test_hysteresis_keeps_moving_between_stop_and_start(self):
        self.t.update(1.0, 0.0)
        o = self.t.update(0.12, 1.0)
        self.assertEqual(o.action, "pulse")
        t = PanTracker()
        t.update(0.0, 0.0)
        o = t.update(0.12, 0.1)
        self.assertEqual((o.state, o.action), ("CENTERED", "none"))

    def test_settle_end_inside_stop_centers_with_brake(self):
        self.t.update(1.0, 0.0)
        o = self.t.update(0.0, 1.0)
        self.assertEqual((o.state, o.action, o.camera_moving), ("CENTERED", "brake", False))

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
        o = self.t.update(0.2, 0.31)  # gap 0.21 <= lost_hold, keeps smoothing
        self.assertAlmostEqual(o.error, 0.65 * 0.2 + 0.35 * 0.13)
        o = self.t.update(0.8, 2.0)  # long gap, resets
        self.assertAlmostEqual(o.error, 0.8)

    def test_settling_errors_do_not_feed_smoothing(self):
        self.t.update(1.0, 0.0)
        self.t.update(-1.0, 0.1)
        o = self.t.update(0.5, 0.21)
        self.assertAlmostEqual(o.error, 0.5)
        self.assertEqual(o.action, "pulse")
        self.assertGreater(o.speed, 0)
        t = PanTracker()
        t.update(1.0, 0.0)
        t.update(1.0, 0.1)
        o = t.update(-0.8, 0.21)
        self.assertAlmostEqual(o.error, -0.8)
        self.assertEqual(o.action, "brake")
        o = t.update(-0.8, 0.24)
        self.assertEqual(o.action, "pulse")
        self.assertLess(o.speed, 0)

    def test_single_opposite_pose_cannot_cause_a_reversal(self):
        self.t.update(1.0, 0.0)
        self.assertEqual(self.t.update(-0.8, 0.21).action, "brake")
        self.assertEqual(self.t.update(-0.12, 0.24).action, "none")
        self.assertEqual(self.t.update(0.0, 0.27).action, "none")

    def test_presence_during_settle_counts_for_lost_hold(self):
        self.t.update(1.0, 0.0)
        o = self.t.update(0.3, 0.2)
        self.assertEqual((o.state, o.error), ("SETTLING", None))
        o = self.t.update(None, 0.4)  # 0.2 s since last in-settle sighting
        self.assertEqual((o.state, o.action), ("LOST", "none"))
        self.assertEqual(self.t.update(None, 0.51).state, "IDLE")

    def test_nan_error_is_no_subject(self):
        o = self.t.update(float("nan"), 0.0)
        self.assertEqual((o.state, o.action, o.error), ("IDLE", "none", None))

    def test_from_env_rejects_bad_speed(self):
        for bad in ("nan", "inf", "-inf", "0", "-0.1"):
            with self.assertRaisesRegex(ValueError, "SERVO_SPEED"):
                TrackerConfig.from_env({"SERVO_SPEED": bad})

    def test_reset_returns_to_fresh_idle(self):
        self.t.update(0.0, 0.0)
        self.t.reset()
        self.assertEqual(self.t.update(None, 0.1).action, "none")
        o = self.t.update(0.2, 0.2)
        self.assertAlmostEqual(o.error, 0.2)  # no smoothing history
        self.t.reset()
        self.assertEqual(self.t.update(None, 5.0).state, "IDLE")

    def test_from_env_reads_overrides(self):
        c = TrackerConfig.from_env({"SERVO_INVERT": "1", "SERVO_SPEED": "0.1"})
        self.assertTrue(c.invert)
        self.assertAlmostEqual(c.speed, 0.1)
        self.assertEqual(TrackerConfig.from_env({}), TrackerConfig())
        self.assertTrue(TrackerConfig.from_env({"SERVO_INVERT": "On"}).invert)
        self.assertFalse(TrackerConfig.from_env({"SERVO_INVERT": "0"}).invert)
        self.assertFalse(hasattr(TrackerConfig(), "neutral_trim"))
        with self.assertRaisesRegex(ValueError, "SERVO_SPEED"):
            TrackerConfig.from_env({"SERVO_SPEED": "fast"})


if __name__ == "__main__":
    unittest.main()
