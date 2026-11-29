"""Adapter contracts using mocks only; no broker or time-series service is started."""

import json
import unittest
from unittest.mock import Mock

from backend.engine import FocusGuardEngine
from backend.events import EventType
from backend.integrations import InfluxWriter, MqttBridge
from backend.sinks import MqttEventSink
from backend.storage import Store


class MqttBoundaryTests(unittest.TestCase):
    def test_bridge_publishes_no_actuator_or_config_topic(self):
        bridge = MqttBridge()
        bridge.client = Mock()
        bridge.status = "connected"
        store = Store(":memory:")
        self.addCleanup(store.close)
        engine = FocusGuardEngine(store, mode="hardware", now=1000, sinks=[MqttEventSink(bridge)])
        engine.set_mode("demo", 1001)
        engine.event(EventType.POSTURE_WARNING, "Demo warning.", 1002)
        engine.set_mode("hardware", 1003)
        engine.step(1004)
        engine.event(EventType.POSTURE_WARNING, "A test violation.", 1040)
        topics = {call.args[0] for call in bridge.client.publish.call_args_list}
        self.assertEqual(topics, {"focusguard/system/event"})
        self.assertFalse(hasattr(bridge, "publish"))
        for call in bridge.client.publish.call_args_list:
            self.assertEqual(call.kwargs, {"qos": 1, "retain": False})

    def test_events_are_dropped_while_disconnected(self):
        bridge = MqttBridge()
        bridge.client = Mock()
        bridge.status = "offline"
        bridge.publish_event({"id": "1", "event_type": "X", "severity": "info", "message": "m", "timestamp": "t",
                              "mode": "hardware", "vision_source": "hardware_camera", "vision_input": None})
        bridge.client.publish.assert_not_called()


class InfluxContractTests(unittest.TestCase):
    def test_v2_conditions_include_desk_sensor_fields_and_score_version(self):
        point = {"timestamp": "2026-10-24T00:00:00Z", "mode": "hardware", "score_version": 2,
                 "score_coverage_percent": 65, "noise_dbfs": -44, "occupancy_input": 1,
                 "gyro_x": 3, "gyro_y": -4, "gyro_z": 0}
        line = InfluxWriter.line(point)
        self.assertTrue(line.startswith("desk_conditions,mode=hardware,score_version=2 "))
        for field in ("score_coverage_percent=65.0", "noise_dbfs=-44.0", "occupancy_input=1.0",
                      "gyro_x=3.0", "gyro_y=-4.0", "gyro_z=0.0"):
            self.assertIn(field, line)

    def test_influx_line_includes_accel_fields_and_omits_none_or_nan(self):
        point = {
            "timestamp": "2026-10-24T00:00:00Z", "mode": "hardware", "score_version": 2,
            "accel_x": 0.12, "accel_y": 0.08, "accel_z": 0.05, "accel_dyn_g": 0.15,
        }
        line = InfluxWriter.line(point)
        for field in ("accel_x=0.12", "accel_y=0.08", "accel_z=0.05", "accel_dyn_g=0.15"):
            self.assertIn(field, line)

        missing = InfluxWriter.line({
            "timestamp": "2026-10-24T00:00:00Z", "mode": "hardware",
            "accel_x": None, "accel_y": float("nan"), "accel_z": 0.05, "accel_dyn_g": None,
        })
        self.assertNotIn("accel_x=", missing)
        self.assertNotIn("accel_y=", missing)
        self.assertIn("accel_z=0.05", missing)
        self.assertNotIn("accel_dyn_g=", missing)

    def test_influx_line_fields(self):
        point = {"timestamp": "2026-10-24T00:00:00Z", "mode": "hardware", "lux_estimate": 320.5,
                 "temperature_c": 24.0}
        self.assertIn("lux_estimate=320.5", InfluxWriter.line(point))
        self.assertNotIn("lux_estimate", InfluxWriter.line({**point, "lux_estimate": None}))

    def test_conditions_and_events_include_only_known_vision_source_strings(self):
        point = {"timestamp": "2026-10-24T00:00:00Z", "mode": "demo", "posture": "GOOD"}
        event = {**point, "measurement": "desk_events", "event_type": "VISION_SOURCE_CHANGED", "message": "Camera selected."}
        for record in [point, event]:
            for source in ["simulated", "pc_camera", "hardware_camera"]:
                with self.subTest(measurement=record.get("measurement"), source=source):
                    line = InfluxWriter.line({**record, "vision_source": source, "frame": "private"})
                    self.assertIn(f'vision_source="{source}"', line)
                    self.assertNotIn("frame=", line)
                    self.assertNotIn("private", line)
            self.assertNotIn("vision_source=", InfluxWriter.line({**record, "vision_source": "unknown"}))
            line = InfluxWriter.line({**record, "vision_source": 'camera"\ninjected=1'})
            self.assertNotIn("vision_source=", line)
            self.assertNotIn("injected", line)

    def test_conditions_have_numeric_and_boolean_fields_without_unknown_or_nan_values(self):
        point = {
            "timestamp": "2026-10-24T00:00:00Z", "mode": "hardware",
            "score": float("nan"), "noise_dbfs": None, "temperature_c": 24,
            "session_seconds": 75, "posture": "GOOD", "occupied": True,
            "person_detected": True, "vision_available": True, "buzzer": True, "session_active": True,
            # Removed hardware fields from an old point are not written.
            "lux": 300, "distance_cm": 60, "pressure_hpa": 1009, "lamp_percent": 35, "motion": False, "fan": False,
        }
        line = InfluxWriter.line(point)
        self.assertTrue(line.startswith("desk_conditions,mode=hardware "))
        for field in ("temperature_c=24.0", "session_seconds=75.0"):
            self.assertIn(field, line)
        for field in ("occupied=true", "person_detected=true", "vision_available=true", "buzzer=true", "session_active=true", "good_posture=true"):
            self.assertIn(field, line)
        self.assertNotIn("score=", line)
        self.assertNotIn("noise_dbfs=", line)
        self.assertNotIn("nan", line.lower())
        for removed in ("lux=", "distance_cm=", "pressure_hpa=", "lamp_percent=", "motion=", "fan="):
            self.assertNotIn(removed, line)

    def test_event_line_escapes_tags_strings_and_newlines(self):
        event = {
            "measurement": "desk_events", "timestamp": "2026-10-24T00:00:00Z", "mode": "hardware",
            "event_type": "TEST EVENT,tag=value", "severity": "warning",
            "message": 'A "quoted" message\\path\nsecond line', "session_id": 'session"id',
        }
        line = InfluxWriter.line(event)
        self.assertTrue(line.startswith("desk_events,mode=hardware,"))
        self.assertIn("event_type=TEST\\ EVENT\\,tag\\=value", line)
        self.assertIn('message="', line)
        self.assertIn('\\"quoted\\"', line)
        self.assertNotIn("\n", line)
        self.assertNotIn("\r", line)


if __name__ == "__main__":
    unittest.main()
