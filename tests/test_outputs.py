"""OutputBus: stored events, isolated sinks and sample listeners, and the bounded buzzer pulse."""

import logging
import unittest

from backend.core.outputs import BuzzerPulse, EventContext, OutputBus, effective_vision_input
from backend.events import EventType
from backend.storage import Store


class Recorder:
    def __init__(self, store=None):
        self.store = store
        self.events = []
        self.stored_first = []

    def handle(self, event):
        if self.store is not None:
            self.stored_first.append(any(saved["id"] == event["id"] for saved in self.store.events()))
        self.events.append(event)


class Exploding:
    def handle(self, event):
        raise RuntimeError("boom")


def point(timestamp="1970-01-01T00:16:40Z"):
    return {"timestamp": timestamp, "mode": "hardware", "vision_source": "hardware_camera", "score": None}


class OutputBusTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        self.context = EventContext(mode="hardware", vision_source="hardware_camera", vision_input="python_backend")
        self.bus = OutputBus(self.store, lambda: self.context)

    def test_emit_stores_before_sinks_and_survives_a_failing_sink(self):
        recorder = Recorder(self.store)
        self.bus.add_sink(Exploding())
        self.bus.add_sink(recorder)
        with self.assertLogs("focusguard.engine", logging.WARNING) as logs:
            event = self.bus.emit(EventType.SESSION_STARTED, "Study session started.", 1_000.0)
        self.assertEqual([saved["id"] for saved in self.store.events()], [event["id"]])
        self.assertEqual(recorder.events, [event])
        self.assertEqual(recorder.stored_first, [True])
        self.assertEqual(len(logs.records), 1)
        self.assertIn("sink=Exploding", logs.output[0])
        self.assertIn("RuntimeError: boom", logs.output[0])

    def test_failing_sample_listener_keeps_the_sample(self):
        received = []

        def explode(sample):
            raise RuntimeError("boom")

        self.bus.add_sample_listener(explode)
        self.bus.add_sample_listener(received.append)
        sample = point()
        with self.assertLogs("focusguard.engine", logging.WARNING) as logs:
            self.bus.record_sample(1_000.0, None, sample)
        self.assertEqual(self.store.history(), [sample])
        self.assertEqual(received, [sample])
        self.assertEqual(len(logs.records), 1)
        self.assertIn("RuntimeError: boom", logs.output[0])

    def test_emit_rejects_unknown_vision_source(self):
        with self.assertRaises(ValueError):
            self.bus.emit(EventType.MODE_CHANGED, "bad", 1_000.0, vision_source="gateway")
        with self.assertRaises(ValueError):
            self.bus.emit(EventType.MODE_CHANGED, "bad", 1_000.0, vision_input="usb")
        self.assertEqual(self.store.events(), [])

    def test_emit_uses_the_context_and_derives_input_from_an_overridden_source(self):
        self.context = EventContext(mode="demo", vision_source="pc_camera", vision_input="pc_camera")
        event = self.bus.emit(EventType.MODE_CHANGED, "m", 1_000.0)
        self.assertEqual((event["mode"], event["vision_source"], event["vision_input"]), ("demo", "pc_camera", "pc_camera"))
        overridden = self.bus.emit(EventType.MODE_CHANGED, "m", 1_000.0, vision_source="simulated")
        self.assertEqual((overridden["vision_source"], overridden["vision_input"]), ("simulated", None))
        explicit = self.bus.emit(EventType.MODE_CHANGED, "m", 1_000.0, vision_source="simulated", vision_input="python_backend",
                                 mode="hardware")
        self.assertEqual((explicit["mode"], explicit["vision_input"]), ("hardware", "python_backend"))

    def test_effective_vision_input_mapping(self):
        self.assertEqual(effective_vision_input("pc_camera", "pc_camera"), "pc_camera")
        self.assertEqual(effective_vision_input("pc_camera", "python_backend"), "python_backend")
        self.assertEqual(effective_vision_input("hardware_camera", "pc_camera"), "python_backend")
        self.assertIsNone(effective_vision_input("simulated", "python_backend"))

    def test_buzzer_pulse_is_bounded_to_one_second(self):
        buzzer = BuzzerPulse()
        self.assertEqual(buzzer.until, 0.0)
        buzzer.pulse(10)
        self.assertTrue(buzzer.on(10.5, enabled=True, active=True))
        self.assertFalse(buzzer.on(11.0, enabled=True, active=True))
        self.assertFalse(buzzer.on(10.5, enabled=False, active=True))
        self.assertFalse(buzzer.on(10.5, enabled=True, active=False))
        buzzer.reset()
        self.assertEqual(buzzer.until, 0.0)
        self.assertFalse(buzzer.on(10.5, enabled=True, active=True))

    def test_bus_exposes_its_buzzer(self):
        self.assertIsInstance(self.bus.buzzer, BuzzerPulse)


if __name__ == "__main__":
    unittest.main()
