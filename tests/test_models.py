"""Strict settings and per-source payload models."""

import unittest

from pydantic import ValidationError

from backend.models import (
    SOURCES, AudioPayload, ChairMovementPayload, ChairOccupancyPayload, EnvironmentPayload, ScoreWeights,
    Settings, VisionPayload)

LEGACY_DEFAULT_SETTINGS = {
    "posture_warning_seconds": 30.0,
    "lean_warning_seconds": 180.0,
    "noise_warning_seconds": 10.0,
    "environment_warning_seconds": 120.0,
    "warm_warning_c": 30.0,
    "warning_cooldown_seconds": 60.0,
    "break_interval_minutes": 45.0, "eye_break_interval_minutes": 20.0,
    "break_duration_seconds": 120.0, "occupancy_pause_seconds": 15.0,
    "occupancy_end_minutes": 15.0, "sensor_stale_seconds": 15.0,
    "noise_warning_dbfs": -20.0, "confidence_min": 0.6,
    "auto_session": True, "adaptive_reminders": True,
    "buzzer_enabled": True, "cloud_ai_consent": False,
    "weights": {"noise": .30, "temperature": .20, "humidity": .15, "posture": .35},
}


class SettingsTests(unittest.TestCase):
    def test_settings_defaults_match_legacy(self):
        self.assertEqual(Settings().model_dump(), {**LEGACY_DEFAULT_SETTINGS, "quiet_dbfs": -50.0})

    def test_saved_settings_bad_key_falls_back_per_key(self):
        loaded = Settings.load({"posture_warning_seconds": 5000, "noise_warning_seconds": 20, "light_target_lux": 300})
        self.assertEqual(loaded.posture_warning_seconds, 30.0)
        self.assertEqual(loaded.noise_warning_seconds, 20.0)
        self.assertNotIn("light_target_lux", loaded.model_dump())

    def test_saved_weights_for_other_components_fall_back(self):
        loaded = Settings.load({"weights": {"lighting": .1, "noise": .1, "thermal": .1, "posture": .2, "distance": .5}})
        self.assertEqual(loaded.weights, Settings().weights)

    def test_saved_quiet_above_warning_falls_back(self):
        self.assertEqual(Settings.load({"quiet_dbfs": -10}).quiet_dbfs, -50.0)

    def test_saved_low_warning_keeps_warning_and_moves_quiet(self):
        for saved, warning, quiet in (({"noise_warning_dbfs": -60}, -60.0, -90.0), ({"noise_warning_dbfs": -50}, -50.0, -80.0), ({"noise_warning_dbfs": -40}, -40.0, -50.0),
                                      ({"noise_warning_dbfs": -90}, -20.0, -50.0)):
            with self.subTest(saved=saved):
                loaded = Settings.load(saved)
                self.assertEqual((loaded.noise_warning_dbfs, loaded.quiet_dbfs), (warning, quiet))

    def test_saved_quiet_and_warning_are_independent_of_key_order(self):
        for saved in ({"quiet_dbfs": -10, "noise_warning_dbfs": -5}, {"noise_warning_dbfs": -5, "quiet_dbfs": -10}):
            with self.subTest(saved=saved):
                loaded = Settings.load(saved)
                self.assertEqual((loaded.noise_warning_dbfs, loaded.quiet_dbfs), (-5.0, -10.0))

    def test_weights_must_sum_to_one(self):
        with self.assertRaises(ValidationError):
            ScoreWeights(noise=.5, temperature=.5, humidity=.5, posture=.5)
        ScoreWeights(noise=.25, temperature=.25, humidity=.25, posture=.2505)

    def test_settings_are_strict_and_frozen(self):
        for bad in ({"auto_session": 1}, {"posture_warning_seconds": True}, {"posture_warning_seconds": float("nan")}):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                Settings.model_validate(bad)
        with self.assertRaises(ValidationError):
            Settings().posture_warning_seconds = 5.0


class PayloadTests(unittest.TestCase):
    def test_every_source_has_a_spec_with_disjoint_fields(self):
        for spec in SOURCES.values():
            self.assertFalse(spec.sensor_fields & spec.diagnostic_fields)
            self.assertNotIn("timestamp", spec.fields)
        self.assertIn("lux_estimate", SOURCES["vision"].sensor_fields)
        self.assertIn("tracker_state", SOURCES["vision"].diagnostic_fields)

    def test_chair_occupancy_is_the_integer_zero_or_one(self):
        self.assertEqual(ChairOccupancyPayload(occupied=1).occupied, 1)
        for bad in (True, False, 0.0, 2, "1"):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                ChairOccupancyPayload.model_validate({"occupied": bad})

    def test_ranges_and_non_finite_values_are_rejected(self):
        for model, bad in ((EnvironmentPayload, {"temperature_c": 90}), (EnvironmentPayload, {"humidity_percent": float("inf")}),
                           (AudioPayload, {"noise_dbfs": 3}), (ChairMovementPayload, {"gyro_x": 2001}),
                           (VisionPayload, {"lux_estimate": -1}), (VisionPayload, {"tracker_state": "SPINNING"}),
                           (VisionPayload, {"camera_moving": "yes"}), (VisionPayload, {"posture": "FOCUSED"})):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                model.model_validate(bad)

    def test_none_and_envelope_fields_are_accepted(self):
        payload = VisionPayload.model_validate({"person_detected": None, "device_id": "cam", "timestamp": "x", "sequence": 3})
        self.assertIsNone(payload.person_detected)

    def test_chair_movement_accel_validation(self):
        valid = ChairMovementPayload.model_validate({
            "accel_x": -16.0, "accel_y": 0.25, "accel_z": 16.0, "accel_dyn_g": 0.0,
        })
        self.assertEqual((valid.accel_x, valid.accel_y, valid.accel_z, valid.accel_dyn_g), (-16.0, 0.25, 16.0, 0.0))
        valid_max = ChairMovementPayload.model_validate({"accel_dyn_g": 16.0})
        self.assertEqual(valid_max.accel_dyn_g, 16.0)
        for bad in (
            {"accel_x": -16.1}, {"accel_x": 16.1}, {"accel_x": float("nan")},
            {"accel_y": 17.0}, {"accel_z": float("inf")}, {"accel_z": True},
            {"accel_dyn_g": -0.01}, {"accel_dyn_g": 16.1}, {"accel_dyn_g": float("nan")},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                ChairMovementPayload.model_validate(bad)

    def test_chair_occupancy_imu_available_validation(self):
        self.assertIs(ChairOccupancyPayload(occupied=1, imu_available=True).imu_available, True)
        self.assertIs(ChairOccupancyPayload(occupied=1, imu_available=False).imu_available, False)
        self.assertIsNone(ChairOccupancyPayload(occupied=1).imu_available)
        for bad in ({"occupied": 1, "imu_available": 1}, {"occupied": 1, "imu_available": "true"}):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                ChairOccupancyPayload.model_validate(bad)


if __name__ == "__main__":
    unittest.main()
