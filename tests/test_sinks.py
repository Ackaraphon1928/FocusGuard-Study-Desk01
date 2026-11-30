"""Event sinks: fan-out after storage, MQTT hardware events, the beep-flagged buzzer."""

import json
import logging
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from backend.engine import AUDIO_SOURCE, CHAIR_SOURCE, ENVIRONMENT_SOURCE, VISION_SOURCE, FocusGuardEngine
from backend.events import EventType
from backend.integrations import MqttBridge
from backend.main import create_app
from backend.rules import WarningRule
from backend.sinks import BuzzerSink, MqttEventSink
from backend.storage import Store


def desk(posture="GOOD"):
    return {
        CHAIR_SOURCE: {"occupied": 1},
        ENVIRONMENT_SOURCE: {"temperature_c": 25, "humidity_percent": 50},
        AUDIO_SOURCE: {"noise_dbfs": -55},
        VISION_SOURCE: {"person_detected": True, "posture": posture, "confidence": .95, "fps": 18, "vision_available": True},
    }


class Recorder:
    def __init__(self):
        self.events = []

    def handle(self, event):
        self.events.append(event)


class Exploding:
    def handle(self, event):
        raise RuntimeError("boom")


class SinkTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        self.now = 1_000.0
        self.store_used = False

    def engine(self, mode="hardware", sinks=(), rules=None, **settings):
        if self.store_used:
            self.store = Store(":memory:")  # settings persist in the store; start each engine clean
            self.addCleanup(self.store.close)
        self.store_used = True
        engine = FocusGuardEngine(self.store, mode=mode, now=self.now, sinks=sinks, rules=rules)
        engine.patch_settings({"posture_warning_seconds": 3, "warning_cooldown_seconds": 10,
                               "occupancy_pause_seconds": 3, "adaptive_reminders": False, **settings}, self.now)
        return engine

    def run_slouch(self, engine, seconds=8):
        for _ in range(seconds):
            self.now += 1
            engine.step(self.now, desk("SLOUCH"))

    def test_failing_sink_does_not_break_others(self):
        recorder = Recorder()
        engine = self.engine(sinks=[Exploding(), recorder])
        with self.assertLogs("focusguard.engine", logging.WARNING) as logs:
            event = engine.event(EventType.SUMMARY_CREATED, "x", self.now)
        self.assertEqual(recorder.events[-1], event)
        self.assertTrue(any("sink=Exploding" in line for line in logs.output))
        self.assertTrue(any("error=RuntimeError: boom" in line and "\n" not in line for line in logs.output))
        self.assertIn(event["id"], [e["id"] for e in self.store.events()])

    def test_sinks_see_events_after_they_are_stored(self):
        seen = []
        engine = self.engine()
        engine.add_sink(type("S", (), {"handle": lambda _, e: seen.append(any(r["id"] == e["id"] for r in self.store.events()))})())
        engine.event(EventType.SUMMARY_CREATED, "x", self.now)
        self.assertEqual(seen, [True])

    def test_buzzer_sink_only_beeps_flagged_hardware_events(self):
        cases = {
            "no_beep_flag_absent": ("hardware", {}),
            "demo_mode": ("demo", {}),
            "buzzer_disabled": ("hardware", {"buzzer_enabled": False}),
        }
        for name, (mode, settings) in cases.items():
            with self.subTest(name):
                buzzer = Mock()
                engine = self.engine(mode, [BuzzerSink(buzzer)], **settings)
                if name == "no_beep_flag_absent":
                    engine.event(EventType.POSTURE_WARNING, "plain", self.now)
                else:
                    self.run_slouch(engine)
                    self.assertEqual(engine.session["state"], "ACTIVE")
                    warnings = [e for e in self.store.events() if e["event_type"] == "POSTURE_WARNING"]
                    self.assertTrue(warnings)
                    if name == "demo_mode":
                        # The engine flags the beep; only the sink's mode filter withholds it.
                        self.assertTrue(all(e["beep"] is True for e in warnings))
                buzzer.beep.assert_not_called()
        # Real engine path with no beep-eligible desk: absent chair, then a paused session.
        buzzer = Mock()
        engine = self.engine("hardware", [BuzzerSink(buzzer)])
        absent = desk("SLOUCH")
        absent[CHAIR_SOURCE] = {"occupied": 0}
        for _ in range(8):
            self.now += 1
            engine.step(self.now, absent)
        self.assertIsNone(engine.session)
        self.assertFalse(any(e.get("beep") is True for e in self.store.events()))
        for _ in range(3):
            self.now += 1
            engine.step(self.now, desk())
        self.assertEqual(engine.session["state"], "ACTIVE")
        for _ in range(8):
            self.now += 1
            engine.step(self.now, absent)
        self.assertEqual(engine.session["state"], "PAUSED")
        self.assertFalse(any(e.get("beep") is True for e in self.store.events()))
        buzzer.beep.assert_not_called()
        # Hardware, active and present: exactly one two-beep alert.
        buzzer = Mock()
        engine = self.engine("hardware", [BuzzerSink(buzzer)])
        self.run_slouch(engine)
        self.assertEqual(engine.session["state"], "ACTIVE")
        buzzer.beep.assert_called_once_with(count=2, on_s=0.12, off_s=0.08)
        warning = [e for e in self.store.events(100, mode="hardware") if e["event_type"] == "POSTURE_WARNING"]
        self.assertTrue(warning and warning[0]["beep"] is True)

    def test_warn_flags_beep_only_when_rule_setting_and_session_allow(self):
        cases = [
            ("inactive", False, True, True, False),
            ("buzzer_disabled", True, False, True, False),
            ("rule_does_not_beep", True, True, False, False),
            ("control", True, True, True, True),
        ]
        for name, active, buzzer_enabled, beeps, expected in cases:
            with self.subTest(name):
                buzzer = Mock()
                rule = WarningRule(EventType.POSTURE_WARNING, lambda ctx: True, None, "test rule", beeps=beeps)
                # patch_settings emits an event but never steps, so the rule has not run yet.
                engine = self.engine("hardware", [BuzzerSink(buzzer)], rules=(rule,), buzzer_enabled=buzzer_enabled)
                self.now += 1
                if active:
                    # Chair occupancy alone makes the desk present, so auto_session starts a session.
                    engine.ingest_internal(CHAIR_SOURCE, {"occupied": 1}, self.now)
                engine.step(self.now)
                self.assertEqual(engine.session is not None, active)
                stored = [e for e in self.store.events(100) if e["event_type"] == "POSTURE_WARNING"]
                self.assertEqual(len(stored), 1)
                self.assertEqual(stored[0]["message"], "test rule")
                self.assertIs(stored[0]["beep"], expected)
                if expected:
                    buzzer.beep.assert_called_once_with(count=2, on_s=0.12, off_s=0.08)
                    self.assertEqual(engine.buzzer_until, self.now + 1.0)
                else:
                    buzzer.beep.assert_not_called()
                    self.assertEqual(engine.buzzer_until, 0.0)

    def test_unflagged_warning_does_not_pulse_actuator(self):
        engine = self.engine(buzzer_enabled=False)
        self.run_slouch(engine)
        self.assertTrue(any(e["event_type"] == "POSTURE_WARNING" and e["beep"] is False for e in self.store.events()))
        self.assertFalse(engine.actuators["buzzer"])
        self.assertEqual(engine.buzzer_until, 0.0)

    def test_mqtt_sink_publishes_each_event_once(self):
        bridge = MqttBridge()
        bridge.client = Mock()
        bridge.status = "connected"
        engine = self.engine(sinks=[MqttEventSink(bridge)])
        event = engine.event(EventType.SUMMARY_CREATED, "x", self.now)
        engine.step(self.now + 1)
        engine.step(self.now + 1.1)
        sent = [json.loads(c.args[1]) for c in bridge.client.publish.call_args_list if c.args[0] == "focusguard/system/event"]
        self.assertEqual([e["id"] for e in sent if e["id"] == event["id"]], [event["id"]])
        demo = self.engine("demo", [MqttEventSink(bridge)])
        bridge.client.publish.reset_mock()
        demo.event(EventType.SUMMARY_CREATED, "demo", self.now)
        bridge.client.publish.assert_not_called()


class StateTests(unittest.TestCase):
    def test_state_has_no_actuator_ack(self):
        with patch.dict("os.environ", {"MQTT_ENABLED": "false", "INFLUX_URL": "", "INFLUX_TOKEN": "", "GEMINI_SUMMARY_PROJECT": ""}):
            with TestClient(create_app(db_path=":memory:", mode="hardware", background=False)) as client:
                self.assertNotIn("actuator_ack", client.get("/api/state").json())


if __name__ == "__main__":
    unittest.main()
