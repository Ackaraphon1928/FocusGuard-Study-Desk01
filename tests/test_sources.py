"""SourceRegistry checks: ingest validation, freshness and the sensor snapshot, with no engine."""

import unittest

from backend.core.sources import SourceRegistry
from backend.models import AUDIO_SOURCE, CHAIR_MOVEMENT_SOURCE, CHAIR_SOURCE, ENVIRONMENT_SOURCE, VISION_SOURCE, Settings, iso


GOOD_VISION = {"person_detected": True, "posture": "GOOD", "confidence": .95, "fps": 18, "vision_available": True}


class SourceRegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = 1_000.0
        self.settings = Settings()
        self.registry = SourceRegistry(lambda: self.settings)

    def observe_desk(self) -> None:
        self.registry.ingest(CHAIR_SOURCE, {"occupied": 1}, self.now)
        self.registry.ingest(ENVIRONMENT_SOURCE, {"temperature_c": 25, "humidity_percent": 50}, self.now)
        self.registry.ingest(AUDIO_SOURCE, {"noise_dbfs": -55}, self.now)
        self.registry.ingest(VISION_SOURCE, dict(GOOD_VISION), self.now)

    def test_ingest_acknowledges_and_counts(self) -> None:
        ack = self.registry.ingest(AUDIO_SOURCE, {"noise_dbfs": -48}, self.now)
        self.assertEqual(ack, {"accepted": True, "source": AUDIO_SOURCE, "timestamp": iso(self.now)})
        self.assertEqual(self.registry.metrics["telemetry_messages"], 1)
        self.assertEqual(self.registry.observations[AUDIO_SOURCE].data, {"noise_dbfs": -48})

    def test_partial_snapshot_does_not_keep_omitted_reading_fresh(self) -> None:
        self.observe_desk()
        self.now += 1
        self.registry.ingest(ENVIRONMENT_SOURCE, {"humidity_percent": 53}, self.now)
        self.registry.ingest(AUDIO_SOURCE, {"noise_dbfs": -48}, self.now)
        sensors = self.registry.snapshot(self.now, pc_camera=False)
        self.assertEqual(sensors["noise_dbfs"], -48)
        self.assertEqual(sensors["humidity_percent"], 53)
        self.assertIsNone(sensors["temperature_c"])

    def test_out_of_order_observation_rejected(self) -> None:
        self.registry.ingest(ENVIRONMENT_SOURCE, {"temperature_c": 22, "timestamp": iso(self.now - 100)}, self.now)
        self.assertIsNone(self.registry.snapshot(self.now, pc_camera=False)["temperature_c"])
        self.registry.ingest(ENVIRONMENT_SOURCE, {"temperature_c": 25, "timestamp": iso(self.now)}, self.now)
        with self.assertRaisesRegex(ValueError, "Out-of-order telemetry rejected"):
            self.registry.ingest(ENVIRONMENT_SOURCE, {"temperature_c": 1, "timestamp": iso(self.now - 1)}, self.now)
        self.assertEqual(self.registry.metrics["invalid_messages"], 1)
        self.assertEqual(self.registry.last_error, "Out-of-order telemetry rejected")
        self.assertEqual(self.registry.snapshot(self.now, pc_camera=False)["temperature_c"], 25)

    def test_valid_until_overrides_stale_seconds(self) -> None:
        # Chair occupancy is event-driven: valid until its own horizon, not 15 s.
        self.registry.ingest(CHAIR_SOURCE, {"occupied": 1}, self.now, captured=self.now, valid_until=self.now + 1860)
        chair = self.registry.observations[CHAIR_SOURCE]
        self.assertEqual(self.registry.expiry(chair), self.now + 1860)
        self.assertEqual(self.registry.valid_until(self.now), self.now + 1860)
        self.assertEqual(self.registry.snapshot(self.now + 600, pc_camera=False)["occupied"], 1)
        self.assertTrue(self.registry.fresh(chair, self.now + 1860))
        self.assertFalse(self.registry.fresh(chair, self.now + 1861))
        self.assertIsNone(self.registry.snapshot(self.now + 1861, pc_camera=False)["occupied"])
        self.assertEqual(self.registry.valid_until(self.now + 1861), self.now + 1861)
        # A sensor without its own horizon expires after sensor_stale_seconds,
        # and the earliest fresh expiry wins.
        self.registry.ingest(AUDIO_SOURCE, {"noise_dbfs": -45}, self.now)
        self.assertEqual(self.registry.valid_until(self.now), self.now + self.settings.sensor_stale_seconds)
        self.registry.clear(CHAIR_SOURCE)
        self.assertNotIn(CHAIR_SOURCE, self.registry.observations)
        self.registry.clear(CHAIR_SOURCE)  # an absent known source is not an error
        with self.assertRaisesRegex(ValueError, "Unknown source"):
            self.registry.clear("focusguard/gateway/environment")
        self.assertFalse(self.registry.fresh(None, self.now))

    def test_valid_until_and_captured_are_validated(self) -> None:
        with self.assertRaises(ValueError):
            self.registry.ingest(CHAIR_SOURCE, {"occupied": 1}, self.now, captured=self.now + 31)
        with self.assertRaises(ValueError):
            self.registry.ingest(CHAIR_SOURCE, {"occupied": 1}, self.now, valid_until=float("nan"))
        self.assertEqual(self.registry.metrics["invalid_messages"], 2)
        self.assertEqual(self.registry.observations, {})

    def test_camera_moving_forces_unknown_posture(self) -> None:
        vision = {"posture": "SLOUCH", "confidence": .9, "person_detected": True, "vision_available": True, "fps": 15, "camera_moving": True}
        self.registry.ingest(VISION_SOURCE, vision, self.now)
        self.registry.ingest(CHAIR_SOURCE, {"occupied": 1}, self.now)
        sensors = self.registry.snapshot(self.now, pc_camera=False)
        self.assertEqual(sensors["posture"], "UNKNOWN")
        self.assertNotIn("camera_moving", sensors)
        vision_obs = self.registry.vision()
        assert vision_obs is not None
        self.assertIs(vision_obs.diagnostics["camera_moving"], True)

    def test_gyro_only_while_occupied_and_complete(self) -> None:
        self.registry.ingest(CHAIR_SOURCE, {"occupied": 1}, self.now)
        self.registry.ingest(CHAIR_MOVEMENT_SOURCE, {"gyro_x": 2, "gyro_y": -3, "gyro_z": 4}, self.now)
        sensors = self.registry.snapshot(self.now, pc_camera=False)
        self.assertEqual((sensors["gyro_x"], sensors["gyro_y"], sensors["gyro_z"]), (2, -3, 4))
        # A partial triad is unavailable rather than padded with zeros.
        self.now += 1
        self.registry.ingest(CHAIR_MOVEMENT_SOURCE, {"gyro_x": 120}, self.now)
        sensors = self.registry.snapshot(self.now, pc_camera=False)
        self.assertEqual((sensors["gyro_x"], sensors["gyro_y"], sensors["gyro_z"]), (None, None, None))
        # Movement is unavailable unless the chair reports itself occupied.
        self.now += 1
        self.registry.ingest(CHAIR_SOURCE, {"occupied": 0}, self.now)
        self.registry.ingest(CHAIR_MOVEMENT_SOURCE, {"gyro_x": 5, "gyro_y": 5, "gyro_z": 5}, self.now)
        sensors = self.registry.snapshot(self.now, pc_camera=False)
        self.assertEqual((sensors["gyro_x"], sensors["gyro_y"], sensors["gyro_z"]), (None, None, None))
        self.assertEqual(sensors["occupied"], 0)

    def test_accel_only_while_occupied_and_complete_independent_of_gyro(self) -> None:
        self.registry.ingest(CHAIR_SOURCE, {"occupied": 1}, self.now)
        self.registry.ingest(
            CHAIR_MOVEMENT_SOURCE,
            {"accel_x": 0.12, "accel_y": -0.05, "accel_z": 0.08, "accel_dyn_g": 0.15},
            self.now,
        )
        sensors = self.registry.snapshot(self.now, pc_camera=False)
        self.assertEqual(
            (sensors["accel_x"], sensors["accel_y"], sensors["accel_z"], sensors["accel_dyn_g"]),
            (0.12, -0.05, 0.08, 0.15),
        )
        self.assertEqual((sensors["gyro_x"], sensors["gyro_y"], sensors["gyro_z"]), (None, None, None))

        # Incomplete accel fields stay unavailable even when gyro is complete.
        self.now += 1
        self.registry.ingest(
            CHAIR_MOVEMENT_SOURCE,
            {"gyro_x": 2.0, "gyro_y": 3.0, "gyro_z": 4.0, "accel_x": 0.1, "accel_y": 0.2, "accel_z": 0.3},
            self.now,
        )
        sensors = self.registry.snapshot(self.now, pc_camera=False)
        self.assertEqual((sensors["gyro_x"], sensors["gyro_y"], sensors["gyro_z"]), (2.0, 3.0, 4.0))
        self.assertEqual(
            (sensors["accel_x"], sensors["accel_y"], sensors["accel_z"], sensors["accel_dyn_g"]),
            (None, None, None, None),
        )

        # Vacant chair clears all accel fields.
        self.now += 1
        self.registry.ingest(CHAIR_SOURCE, {"occupied": 0}, self.now)
        self.registry.ingest(
            CHAIR_MOVEMENT_SOURCE,
            {"accel_x": 0.12, "accel_y": -0.05, "accel_z": 0.08, "accel_dyn_g": 0.15},
            self.now,
        )
        sensors = self.registry.snapshot(self.now, pc_camera=False)
        self.assertEqual(
            (sensors["accel_x"], sensors["accel_y"], sensors["accel_z"], sensors["accel_dyn_g"]),
            (None, None, None, None),
        )

    def test_pc_camera_absent_clears_synthetic_occupancy(self) -> None:
        self.settings = Settings(sensor_stale_seconds=2)
        self.registry.ingest(CHAIR_SOURCE, {"occupied": 1}, self.now)
        self.assertFalse(self.registry.pc_camera_present(self.now))
        self.assertIsNone(self.registry.snapshot(self.now, pc_camera=True)["occupied"])
        # Without the PC camera selection the chair vote stands.
        self.assertEqual(self.registry.snapshot(self.now, pc_camera=False)["occupied"], 1)
        self.registry.ingest(VISION_SOURCE, dict(GOOD_VISION), self.now)
        self.assertTrue(self.registry.pc_camera_present(self.now))
        self.assertEqual(self.registry.snapshot(self.now, pc_camera=True)["occupied"], 1)
        self.now += 1
        self.registry.ingest(VISION_SOURCE, {**GOOD_VISION, "person_detected": False, "posture": "NO_PERSON"}, self.now)
        self.assertFalse(self.registry.pc_camera_present(self.now))
        self.assertEqual(self.registry.snapshot(self.now, pc_camera=True)["occupied"], 0)
        self.now += 1
        self.registry.ingest(VISION_SOURCE, {**GOOD_VISION, "confidence": .2}, self.now)
        self.assertFalse(self.registry.pc_camera_present(self.now))
        self.now += 1
        self.registry.ingest(VISION_SOURCE, {**GOOD_VISION, "ambiguous_people": True}, self.now)
        self.assertFalse(self.registry.pc_camera_present(self.now))
        self.now += 1
        self.registry.ingest(VISION_SOURCE, dict(GOOD_VISION), self.now)
        self.assertTrue(self.registry.pc_camera_present(self.now + 2))
        self.assertFalse(self.registry.pc_camera_present(self.now + 3))

    def test_unsupported_field_names_rejected(self) -> None:
        ENV, AUD, VIS = ENVIRONMENT_SOURCE, AUDIO_SOURCE, VISION_SOURCE
        cases: list[tuple[str, object, str]] = [
            ("wrong/topic", {"temperature_c": 10}, "Unknown telemetry source"),
            ("focusguard/gateway/environment", {"temperature_c": 10}, "Unknown telemetry source"),
            (ENV, ["temperature_c"], "Telemetry must be a JSON object"),
            (ENV, {"noise_dbfs": -40}, "unsupported fields: noise_dbfs"),
            (AUD, {"temperature_c": 20}, "unsupported fields: temperature_c"),
            (ENV, {"lux": 10}, "unsupported fields: lux"),
            (ENV, {"pressure_hpa": 1010}, "unsupported fields: pressure_hpa"),
            (AUD, {"noise_db": 40}, "unsupported fields: noise_db"),
            (ENV, {"distance_cm": 60}, "unsupported fields: distance_cm"),
            (ENV, {"gyro_x": 3}, "unsupported fields: gyro_x"),
            (VIS, {"posture": "GOOD", "frame": "bytes"}, "unsupported fields: frame"),
            (AUD, {"noise_dbfs": -40, "audio": "bytes"}, "unsupported fields: audio"),
            (ENV, {"temperature_c": float("nan")}, ""),
            (VIS, {"posture": "FOCUSED"}, ""),
            (VIS, {"posture": "GOOD", "timestamp": "2026-10-24T00:00:00"}, "timestamp must be an ISO 8601 string with a timezone"),
            (ENV, {"temperature_c": 10, "timestamp": iso(self.now + 31)}, "Telemetry timestamp is too far in the future"),
            (ENV, {}, "Telemetry contains no sensor metadata"),
        ]
        for source, payload, message in cases:
            with self.subTest(source=source, payload=payload):
                with self.assertRaisesRegex(ValueError, message):
                    self.registry.ingest(source, payload, self.now)
        self.assertEqual(self.registry.metrics["invalid_messages"], len(cases))
        self.assertEqual(self.registry.metrics["telemetry_messages"], 0)
        self.assertEqual(self.registry.observations, {})
        self.assertIsNotNone(self.registry.last_error)

    def test_reset_metrics_and_clear_all(self) -> None:
        self.observe_desk()
        self.registry.ingest(ENVIRONMENT_SOURCE, {"temperature_c": 25, "timestamp": iso(self.now)}, self.now)
        with self.assertRaises(ValueError):
            self.registry.ingest("wrong/topic", {}, self.now)
        self.registry.reset_metrics()
        self.assertEqual(self.registry.metrics, {"telemetry_messages": 0, "invalid_messages": 0, "latencies_ms": []})
        self.registry.clear_all()
        self.assertEqual(self.registry.observations, {})
        self.assertIsNone(self.registry.vision())
        sensors = self.registry.snapshot(self.now, pc_camera=False)
        self.assertEqual(sensors["posture"], "UNKNOWN")
        self.assertIs(sensors["vision_available"], False)
        self.assertIsNone(sensors["occupied"])


if __name__ == "__main__":
    unittest.main()
