"""Adapter contracts using mocks only; no broker or time-series service is started."""

import json
import unittest
from unittest.mock import Mock

from backend.engine import FocusGuardEngine
from backend.integrations import InfluxWriter, MqttBridge
from backend.storage import Store


class MqttBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.engine = FocusGuardEngine(self.store, mode="demo", now=1000)
        self.bridge = MqttBridge(self.engine)
        self.bridge.client = Mock()
        self.bridge.status = "connected"

    def tearDown(self):
        self.store.close()

    def published(self, topic):
        return [json.loads(call.args[1]) for call in self.bridge.client.publish.call_args_list if call.args[0] == topic]

    def test_demo_never_publishes_actuator_commands_or_replays_events_into_hardware(self):
        self.engine.set_scenario("slouch", 1000)
        self.engine.step(1031)
        self.assertTrue(any(event["mode"] == "demo" for event in self.store.events()))
        self.bridge.publish(1031)
        self.bridge.client.publish.assert_not_called()
        self.engine.set_mode("hardware", 1032)
        self.bridge.publish(1032)
        events = self.published("focusguard/system/event")
        self.assertTrue(events)
        self.assertTrue(all(event["mode"] == "hardware" for event in events))
        self.assertFalse(any(event["event_type"] == "POSTURE_WARNING" for event in events))
        commands = self.published("focusguard/actuator")
        self.assertEqual(len(commands), 1)
        # The buzzer is the only actuator; there is no lamp or fan to stop.
        self.assertEqual(set(commands[0]) - {"command_id", "issued_at", "expires_at"}, {"buzzer"})
        self.assertFalse(commands[0]["buzzer"])

    def test_each_new_hardware_event_is_forwarded_once_without_retention(self):
        self.engine.set_mode("hardware", 1000)
        event = self.engine.event("POSTURE_WARNING", "A test violation.", 1001)
        self.bridge.publish(1001)
        self.bridge.publish(1001.1)
        sent = [row for row in self.published("focusguard/system/event") if row["id"] == event["id"]]
        self.assertEqual(len(sent), 1)
        for call in self.bridge.client.publish.call_args_list:
            if call.args[0] in {"focusguard/system/event", "focusguard/actuator"}:
                self.assertFalse(call.kwargs["retain"])
        settings = self.published("focusguard/config")[0]
        self.assertNotIn("cloud_ai_consent", settings)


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

    def test_conditions_and_events_include_only_known_vision_source_strings(self):
        point = {"timestamp": "2026-10-24T00:00:00Z", "mode": "demo", "posture": "GOOD"}
        event = {**point, "measurement": "desk_events", "event_type": "VISION_SOURCE_CHANGED", "message": "Camera selected."}
        for record in [point, event]:
            for source in ["simulated", "pc_camera", "gateway"]:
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
