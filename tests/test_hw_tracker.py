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

    def test_large_correction_renews_with_ramped_speed_then_switches_to_pulses(self):
        self.t.update(1.0, 0.0)
        self.t.update(1.0, 0.17)
        start = self.t.update(1.0, 0.21)
        faster = self.t.update(1.0, 0.23)
        slower = self.t.update(0.4, 0.27)
        self.assertEqual([o.action for o in (start, faster, slower)], ["pulse"] * 3)
        self.assertEqual([o.seconds for o in (start, faster, slower)], [0.085] * 3)
        self.assertAlmostEqual(start.speed, 0.04)
        self.assertGreater(faster.speed, start.speed)
        self.assertLessEqual(faster.speed, 0.06)
        self.assertLess(slower.speed, faster.speed)
        stop = self.t.update(0.2, 0.30)
        self.assertEqual((stop.state, stop.action, stop.camera_moving), ("SETTLING", "brake", True))
        self.assertEqual(self.t.update(0.2, 0.38).action, "none")
        fine = self.t.update(0.2, 0.43)
        self.assertEqual(fine.action, "pulse")
        self.assertLess(fine.seconds, 0.05)
        self.assertEqual(self.t.update(0.16, 0.45).action, "none")

    def test_continuous_panning_brakes_when_observation_cannot_renew(self):
        for error, now, captured in (
            (None, 0.26, 0.26),
            (1.0, 0.28, 0.21),  # repeated frame
            (1.0, 0.30, 0.22),  # slow inference
            (1.0, 0.34, 0.34),  # missed command window even with a fresh frame
            (-1.0, 0.26, 0.26),  # drive direction changed
        ):
            with self.subTest(error=error, now=now, captured=captured):
                t = PanTracker()
                t.update(1.0, 0.0)
                t.update(1.0, 0.20)
                self.assertAlmostEqual(t.update(1.0, 0.24, captured_at=0.21).speed, 0.04)
                stop = t.update(error, now, captured_at=captured)
                self.assertEqual((stop.state, stop.action, stop.camera_moving), ("SETTLING", "brake", True))

    def test_slow_pose_cadence_keeps_using_bounded_corrections(self):
        self.t.update(1.0, 0.0)
        self.t.update(1.0, 0.12)
        o = self.t.update(1.0, 0.24)
        self.assertEqual((o.action, o.speed, o.seconds), ("pulse", 0.08, 0.085))
        self.assertEqual(self.t.update(1.0, 0.27).action, "none")

    def test_continuous_panning_without_progress_falls_back_to_full_pulse_speed(self):
        self.t.update(1.0, 0.0)
        self.t.update(1.0, 0.17)
        self.assertAlmostEqual(self.t.update(1.0, 0.21).speed, 0.04)
        for now in (0.27, 0.33, 0.39, 0.45, 0.50):
            self.assertEqual(self.t.update(1.0, now).action, "pulse")
        self.assertEqual(self.t.update(1.0, 0.52).action, "brake")
        self.t.update(1.0, 0.62)
        o = self.t.update(1.0, 0.65)
        self.assertEqual((o.action, o.speed, o.seconds), ("pulse", 0.08, 0.085))

    def test_calibrated_move_revises_budget_through_old_near_center_cutoff(self):
        cfg = TrackerConfig.from_env({
            "SERVO_PAN_LEFT": ".035,.4,1.4,.02",
            "SERVO_PAN_RIGHT": ".04,.5,1.5,.03",
            "SERVO_INVERT": "1",
        })
        t = PanTracker(cfg)
        t.update(0.0, 0.0, motion_until=0.0)
        start = t.update(0.5, 0.04, motion_until=0.0)
        self.assertEqual(start.action, "move")
        self.assertEqual((start.move.speed, start.move.renew), (-0.08, False))
        self.assertEqual(start.move.calibration.min_speed, 0.04)
        update = t.update(0.2, 0.08, captured_at=0.07, motion_until=0.125)
        self.assertEqual(update.action, "move")
        self.assertEqual((update.move.distance, update.move.captured_at, update.move.renew), (0.10, 0.07, True))
        brake = t.update(0.12, 0.12, motion_until=0.11)
        self.assertEqual((brake.action, brake.camera_moving), ("brake", True))
        self.assertEqual(t.update(0.12, 0.23, motion_until=0.12).action, "none")
        self.assertEqual(t.update(0.12, 0.25, motion_until=0.12).state, "CENTERED")

    def test_calibrated_move_brakes_on_loss_or_reversal_then_settles(self):
        cfg = TrackerConfig.from_env({
            "SERVO_PAN_LEFT": ".04,.5,1.5,.03",
            "SERVO_PAN_RIGHT": ".04,.5,1.5,.03",
        })
        for error in (None, -0.5):
            with self.subTest(error=error):
                t = PanTracker(cfg)
                t.update(0.0, 0.0, motion_until=0.0)
                self.assertEqual(t.update(0.5, 0.04, motion_until=0.0).action, "move")
                brake = t.update(error, 0.08, motion_until=0.125)
                self.assertEqual((brake.action, brake.camera_moving), ("brake", True))
                self.assertEqual(t.update(-0.5, 0.10, motion_until=0.08).action, "none")
                self.assertEqual(t.update(-0.5, 0.21, motion_until=0.08).action, "brake")
                correction = t.update(-0.5, 0.24, motion_until=0.08)
                self.assertEqual((correction.action, correction.speed), ("pulse", -0.08))

    def test_calibrated_move_requires_valid_calibration_in_both_directions(self):
        for bad in ("", ".08,.5,1.5,.03", ".04,1.5,.5,.03", ".04,.5,1.5,nan"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "SERVO_PAN_RIGHT"):
                TrackerConfig.from_env({"SERVO_PAN_LEFT": ".04,.5,1.5,.03", "SERVO_PAN_RIGHT": bad})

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
