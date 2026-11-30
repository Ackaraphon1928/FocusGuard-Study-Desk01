"""The hardware runtime feeds sensors to the engine and reports each part's status."""

import logging
import os
import threading
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.engine import FocusGuardEngine
from backend.hardware import factory
from backend.hardware.factory import Hardware
from backend.hardware.fakes import LoggingBuzzer, LoggingServo, ScriptedFrameSource
from backend.hardware.interfaces import Reading
from backend.hardware_runtime import PART_NAMES, SENSOR_FAILURE_LIMIT, HardwareRuntime
from backend.main import create_app
from backend.storage import Store


class FakeSensor:
    min_interval_s = 3600.0

    def __init__(self, name, values=None):
        self.name = name
        self.values = values or {}
        self.t = 100.0
        self.fail = False
        self.closed = False

    def read(self):
        if self.fail:
            return Reading({}, self.t, False, "boom")
        return Reading(dict(self.values), self.t, True)

    def close(self):
        self.closed = True


class PlainServo:
    """A servo stand-in that is not a LoggingServo."""

    busy_until = 0.0

    def pulse(self, speed, seconds): ...
    def brake(self): ...
    def release(self): ...
    def close(self): ...


class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


def make_runtime(profile="pi", errors=None, tracking=True, servo=None, clock=None, wall=None):
    dht = FakeSensor("dht11", {"temperature_c": 24.0, "humidity_percent": 45.0})
    mic = FakeSensor("mic", {"noise_dbfs": -42.0, "noise_rms": 0.01})
    hardware = Hardware(profile, ScriptedFrameSource([]), servo or LoggingServo(), LoggingBuzzer(),
                        {"dht11": dht, "mic": mic}, errors or {})
    clock = clock or Clock()
    runtime = HardwareRuntime(hardware, tracking=tracking, clock=clock, wall=wall or (lambda: 1_000_000.0))
    return runtime, hardware, dht, mic, clock


class HardwareRuntimeTests(unittest.TestCase):
    def setUp(self):
        quiet = logging.NullHandler()  # keep expected sensor-failure warnings off stderr
        logging.getLogger("backend.hardware.worker").addHandler(quiet)
        self.addCleanup(logging.getLogger("backend.hardware.worker").removeHandler, quiet)
        self.store = Store(":memory:")
        self.engine = FocusGuardEngine(self.store, mode="hardware", now=1_000_000.0)

    def tearDown(self):
        self.store.close()

    def test_pump_ingests_new_readings_once(self):
        runtime, _, dht, _, clock = make_runtime()
        clock.t = 103.0  # the reading is 3 s old
        runtime.workers["dht11"].poll_once()
        self.assertTrue(runtime.pump(self.engine, 1_000_000.0))
        source = self.engine.sources["pi_environment"]
        self.assertAlmostEqual(source.captured, 1_000_000.0 - 3.0)
        self.assertEqual(source.data["temperature_c"], 24.0)
        self.assertFalse(runtime.pump(self.engine, 1_000_001.0))
        self.assertEqual(self.engine.metrics["invalid_messages"], 0)
        runtime.workers["dht11"].poll_once()
        dht.t = 104.0
        runtime.workers["dht11"].poll_once()
        self.assertTrue(runtime.pump(self.engine, 1_000_002.0))

    def test_mic_feeds_only_noise_dbfs(self):
        runtime, _, _, _, _ = make_runtime()
        runtime.workers["mic"].poll_once()
        self.assertTrue(runtime.pump(self.engine, 1_000_000.0))
        self.assertEqual(dict(self.engine.sources["pi_audio"].data), {"noise_dbfs": -42.0})

    def test_pump_ignored_in_demo_mode(self):
        runtime, *_ = make_runtime()
        runtime.workers["dht11"].poll_once()
        demo = FocusGuardEngine(self.store, mode="demo", now=1_000_000.0)
        self.assertFalse(runtime.pump(demo, 1_000_000.0))
        self.assertNotIn("pi_environment", demo.sources)

    def test_failing_sensor_ages_out_to_none(self):
        runtime, _, dht, _, clock = make_runtime()
        clock.t = 100.0
        runtime.workers["dht11"].poll_once()
        runtime.pump(self.engine, 1_000_000.0)
        self.engine.step(1_000_000.0)
        self.assertEqual(self.engine.sensors["temperature_c"], 24.0)
        dht.fail = True
        for step in range(1, 17):
            clock.t = 100.0 + step
            runtime.workers["dht11"].poll_once()
            runtime.pump(self.engine, 1_000_000.0 + step)
        self.engine.step(1_000_016.0)
        self.assertIsNone(self.engine.sensors["temperature_c"])

    def test_failed_part_is_unavailable_and_others_work(self):
        runtime, *_ = make_runtime(errors={"servo": "no pwm"})
        snapshot = runtime.snapshot()
        self.assertEqual(snapshot["parts"]["servo"], {"status": "unavailable", "error": "no pwm"})
        self.assertFalse(snapshot["tracking"]["enabled"])
        self.assertIsNone(runtime.tracker)
        runtime.workers["mic"].poll_once()
        self.assertTrue(runtime.pump(self.engine, 1_000_000.0))

    def running(self, runtime):
        runtime.start()
        self.addCleanup(runtime.stop)
        runtime._running = True  # workers stay idle; the tests poll by hand

    def test_failing_sensor_is_unavailable_with_error_and_one_warning(self):
        runtime, _, dht, _, _ = make_runtime()
        self.running(runtime)
        dht.fail = True
        with self.assertLogs("backend.hardware.worker", "WARNING") as logs:
            runtime.workers["dht11"].poll_once()
            self.assertEqual(runtime.snapshot()["parts"]["dht11"], {"status": "unavailable", "error": "boom"})
            runtime.workers["dht11"].poll_once()
            runtime.workers["dht11"].poll_once()
        self.assertEqual(len(logs.output), 1)
        self.assertIn("boom", logs.output[0])
        self.assertEqual(runtime.snapshot()["parts"]["mic"]["status"], "ok")

    def test_sensor_unavailable_after_repeated_failures_following_a_good_read(self):
        runtime, _, dht, _, _ = make_runtime()
        self.running(runtime)
        worker = runtime.workers["dht11"]
        worker.poll_once()
        dht.fail = True
        with self.assertLogs("backend.hardware.worker", "WARNING"):
            for _ in range(SENSOR_FAILURE_LIMIT - 1):
                worker.poll_once()
                self.assertEqual(runtime.snapshot()["parts"]["dht11"]["status"], "ok")
            worker.poll_once()
        self.assertEqual(runtime.snapshot()["parts"]["dht11"], {"status": "unavailable", "error": "boom"})

    def test_sensor_recovery_is_ok_and_logs_info(self):
        runtime, _, dht, _, _ = make_runtime()
        self.running(runtime)
        dht.fail = True
        with self.assertLogs("backend.hardware.worker", "WARNING"):
            runtime.workers["dht11"].poll_once()
        dht.fail = False
        with self.assertLogs("backend.hardware.worker", "INFO") as logs:
            runtime.workers["dht11"].poll_once()
        self.assertIn("recovered", logs.output[0])
        self.assertEqual(runtime.snapshot()["parts"]["dht11"], {"status": "ok", "error": None})

    def test_failures_outside_hardware_mode_keep_status(self):
        runtime, _, dht, _, _ = make_runtime()
        dht.fail = True
        with self.assertLogs("backend.hardware.worker", "WARNING"):
            runtime.workers["dht11"].poll_once()
        self.assertEqual(runtime.snapshot()["parts"]["dht11"]["status"], "ok")

    def test_concurrent_sync_mode_starts_each_worker_once(self):
        runtime, *_ = make_runtime()
        runtime.start()
        self.addCleanup(runtime.stop)
        starts = []
        gate = threading.Event()
        for name, worker in runtime.workers.items():
            def slow_start(name=name):
                starts.append(name)
                gate.wait(0.2)
            worker.start = slow_start
        threads = [threading.Thread(target=runtime.sync_mode, args=("hardware",)) for _ in range(2)]
        for t in threads:
            t.start()
        gate.set()
        for t in threads:
            t.join()
        self.assertEqual(sorted(starts), ["dht11", "mic"])

    def test_empty_error_message_falls_back(self):
        runtime, *_ = make_runtime(errors={"buzzer": ""})
        error = runtime.snapshot()["parts"]["buzzer"]["error"]
        self.assertTrue(error)

    def test_import_error_degrades(self):
        runtime = HardwareRuntime(None, tracking=False, import_error="No module named numpy")
        parts = runtime.snapshot()["parts"]
        self.assertEqual(set(parts), set(PART_NAMES))
        for part in parts.values():
            self.assertEqual(part, {"status": "unavailable", "error": "No module named numpy"})
        self.assertFalse(runtime.pump(self.engine, 1_000_000.0))
        runtime.start()
        runtime.sync_mode("hardware")
        runtime.stop()

    def test_profile_none_is_disabled(self):
        runtime = HardwareRuntime.from_env({"HARDWARE_PROFILE": "none"})
        snapshot = runtime.snapshot()
        self.assertEqual(snapshot["profile"], "none")
        for part in snapshot["parts"].values():
            self.assertEqual(part, {"status": "disabled", "error": None})
        self.assertFalse(snapshot["tracking"]["enabled"])
        self.assertIsNone(runtime.servo)
        self.assertIsNone(runtime.buzzer)

    def test_parts_cover_every_factory_part_but_camera(self):
        self.assertEqual(set(PART_NAMES), factory.PARTS - {"camera"})

    def test_laptop_fakes_are_stand_ins_and_force_tracking_off(self):
        runtime, *_ = make_runtime(profile="laptop", tracking=True)
        parts = runtime.snapshot()["parts"]
        self.assertEqual(parts["servo"]["status"], "stand_in")
        self.assertEqual(parts["buzzer"]["status"], "stand_in")
        self.assertEqual(parts["mic"]["status"], "ok")
        self.assertFalse(runtime.snapshot()["tracking"]["enabled"])
        self.assertIsNone(runtime.tracker)

    def test_tracking_enabled_on_real_servo(self):
        runtime, *_ = make_runtime(servo=PlainServo())
        self.assertTrue(runtime.snapshot()["tracking"]["enabled"])
        self.assertIsNotNone(runtime.tracker)
        self.assertEqual(runtime.snapshot()["parts"]["servo"]["status"], "ok")

    def test_from_env_tracking_rules(self):
        def build(env):
            hardware = Hardware(env.get("HARDWARE_PROFILE", "pi"), ScriptedFrameSource([]), LoggingServo(), LoggingBuzzer())
            with patch.object(factory, "build_hardware", return_value=hardware):
                return HardwareRuntime.from_env(env)

        self.assertFalse(build({"HARDWARE_PROFILE": "pi"}).snapshot()["tracking"]["enabled"])  # LoggingServo
        self.assertFalse(build({"HARDWARE_PROFILE": "pi", "PAN_TRACKING": "1"}).snapshot()["tracking"]["enabled"])
        with self.assertRaises(ValueError):
            build({"HARDWARE_PROFILE": "pi", "PAN_TRACKING": "maybe"})

    def test_from_env_real_servo_default_on_and_override_off(self):
        def build(env):
            hardware = Hardware("pi", ScriptedFrameSource([]), PlainServo(), LoggingBuzzer())
            with patch.object(factory, "build_hardware", return_value=hardware):
                return HardwareRuntime.from_env(env)

        self.assertTrue(build({"HARDWARE_PROFILE": "pi"}).snapshot()["tracking"]["enabled"])
        self.assertTrue(build({"HARDWARE_PROFILE": "pi", "PAN_TRACKING": "1"}).snapshot()["tracking"]["enabled"])
        off = build({"HARDWARE_PROFILE": "pi", "PAN_TRACKING": "0"})
        self.assertFalse(off.snapshot()["tracking"]["enabled"])
        self.assertIsNone(off.tracker)

    def test_rejected_reading_does_not_stop_other_sensors(self):
        runtime, _, _, mic, _ = make_runtime()
        mic.values = {"noise_dbfs": 5.0}
        runtime.workers["mic"].poll_once()
        runtime.workers["dht11"].poll_once()
        with self.assertLogs("backend.hardware_runtime", "WARNING"):
            self.assertTrue(runtime.pump(self.engine, 1_000_000.0))
        self.assertIn("pi_environment", self.engine.sources)
        self.assertNotIn("pi_audio", self.engine.sources)

    def test_stale_reading_is_not_reingested_after_mode_switch(self):
        runtime, _, _, _, clock = make_runtime()
        runtime.start()
        runtime.workers["dht11"].poll_once()
        runtime.sync_mode("hardware")
        runtime.sync_mode("demo")
        clock.t = 100.0 + self.engine.settings.sensor_stale_seconds + 1
        self.assertFalse(runtime.pump(self.engine, 1_000_000.0))
        self.assertNotIn("pi_environment", self.engine.sources)
        runtime.stop()

    def test_workers_run_only_in_hardware_mode(self):
        runtime, _, dht, *_ = make_runtime()
        runtime.sync_mode("hardware")
        self.assertFalse(runtime.workers["dht11"]._thread)  # not started before start()
        runtime.start()
        try:
            runtime.sync_mode("demo")
            self.assertIsNone(runtime.workers["dht11"]._thread)
            runtime.sync_mode("hardware")
            thread = runtime.workers["dht11"]._thread
            self.assertTrue(thread and thread.is_alive())
            runtime.sync_mode("demo")
            self.assertFalse(thread.is_alive())
        finally:
            runtime.stop()

    def test_stop_turns_buzzer_off_and_closes(self):
        runtime, hardware, dht, *_ = make_runtime()
        runtime.start()
        runtime.stop()
        self.assertIn(("off",), hardware.buzzer.calls)
        self.assertTrue(dht.closed)
        runtime.sync_mode("hardware")  # stopped runtimes never restart workers
        self.assertIsNone(runtime.workers["dht11"]._thread)


class HardwareApiTests(unittest.TestCase):
    def test_state_reports_hardware_and_demo_switch_turns_buzzer_off(self):
        runtime, hardware, *_ = make_runtime()
        with patch.dict(os.environ, {"MQTT_ENABLED": "false", "INFLUX_URL": "", "INFLUX_TOKEN": "", "GEMINI_SUMMARY_PROJECT": ""}), \
                TemporaryDirectory() as frontend:
            (Path(frontend) / "index.html").write_text("<title>x</title>", encoding="utf-8")
            app = create_app(db_path=":memory:", mode="hardware", background=False, frontend_dir=frontend,
                             hardware_factory=lambda: runtime)
            with TestClient(app) as client:
                state = client.get("/api/state").json()
                self.assertEqual(state["hardware"]["profile"], "pi")
                self.assertEqual(state["hardware"]["parts"]["dht11"]["status"], "ok")
                self.assertTrue(runtime.workers["dht11"]._thread.is_alive())
                hardware.buzzer.calls.clear()
                self.assertEqual(client.post("/api/mode", json={"mode": "demo"}).status_code, 200)
                self.assertIn(("off",), hardware.buzzer.calls)
                self.assertFalse(runtime.workers["dht11"]._thread.is_alive())
        self.assertTrue(hardware.sensors["dht11"].closed)


if __name__ == "__main__":
    unittest.main()
