import logging
import threading
import time
import unittest

from backend.hardware.interfaces import Reading
from backend.hardware.worker import SensorWorker


def good(temp, at=0.0):
    return Reading(values={"temperature_c": temp}, captured_at=at, ok=True)


def bad(at=0.0, error="fail"):
    return Reading(values={"temperature_c": None}, captured_at=at, ok=False, error=error)


class FakeSensor:
    name = "fake"

    def __init__(self, script, min_interval_s=0.0):
        self.script = list(script)
        self.min_interval_s = min_interval_s
        self.reads = 0
        self.closed = False

    def read(self):
        self.reads += 1
        item = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(item, Exception):
            raise item
        return item

    def close(self):
        self.closed = True


class SensorWorkerTests(unittest.TestCase):
    def setUp(self):
        quiet = logging.NullHandler()  # keep expected sensor-failure warnings off stderr
        logging.getLogger("backend.hardware.worker").addHandler(quiet)
        self.addCleanup(logging.getLogger("backend.hardware.worker").removeHandler, quiet)

    def test_latest_keeps_last_good_reading(self):
        worker = SensorWorker(FakeSensor([good(24.0), bad()]), clock=lambda: 0.0)
        worker.poll_once()
        worker.poll_once()
        self.assertEqual(worker.latest().values["temperature_c"], 24.0)
        self.assertEqual(worker.health()["consecutive_failures"], 1)

    def test_exception_in_read_counts_as_failure(self):
        worker = SensorWorker(FakeSensor([OSError("boom")]), clock=lambda: 0.0)
        self.assertIs(worker.poll_once().ok, False)
        self.assertEqual(worker.health()["last_error"], "boom")
        self.assertIsNone(worker.latest())

    def test_fresh_hides_stale(self):
        worker = SensorWorker(FakeSensor([good(24.0, at=0.0)]), clock=lambda: 0.0)
        worker.poll_once()
        self.assertIsNotNone(worker.fresh(15.0, now=10.0))
        self.assertIsNone(worker.fresh(15.0, now=16.0))

    def test_health_reports_age_and_recovery(self):
        t = [0.0]
        worker = SensorWorker(FakeSensor([bad(error="x"), good(1.0, at=2.0)]), clock=lambda: t[0])
        self.assertIsNone(worker.health()["age_s"])
        worker.poll_once()
        self.assertFalse(worker.health()["ok"])
        worker.poll_once()
        t[0] = 5.0
        h = worker.health()
        self.assertTrue(h["ok"])
        self.assertEqual(h["consecutive_failures"], 0)
        self.assertIsNone(h["last_error"])
        self.assertAlmostEqual(h["age_s"], 3.0)

    def test_thread_respects_min_interval_and_stops(self):
        sensor = FakeSensor([good(24.0)], min_interval_s=0.05)
        worker = SensorWorker(sensor)
        worker.start()
        time.sleep(0.2)
        worker.stop()
        self.assertTrue(2 <= sensor.reads <= 6, sensor.reads)
        self.assertFalse(any(t.name == "sensor-fake" and t.is_alive() for t in threading.enumerate()))


if __name__ == "__main__":
    unittest.main()
