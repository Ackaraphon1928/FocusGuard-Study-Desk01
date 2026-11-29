import unittest

from backend.hardware.sensors.dht11 import DHT11Sensor


class FakeDevice:
    """Each script item is an Exception to raise or a (temperature, humidity) pair."""

    def __init__(self, script):
        self.script = list(script)
        self.reads = 0
        self.exited = False
        self._current = None

    @property
    def temperature(self):
        self.reads += 1
        self._current = self.script.pop(0)
        if isinstance(self._current, Exception):
            raise self._current
        return self._current[0]

    @property
    def humidity(self):
        return self._current[1]

    def exit(self):
        self.exited = True


def make(script):
    sleeps = []
    dev = FakeDevice(script)
    return DHT11Sensor(device=dev, sleep=sleeps.append), dev, sleeps


class DHT11Test(unittest.TestCase):
    def test_retries_runtime_error_then_succeeds(self):
        s, _, sleeps = make([RuntimeError("chk"), RuntimeError("chk"), (24.04, 55.0)])
        r = s.read()
        self.assertTrue(r.ok)
        self.assertEqual(r.values, {"temperature_c": 24.0, "humidity_percent": 55.0})
        self.assertEqual(sleeps, [0.25, 0.25])

    def test_three_failures_give_not_ok(self):
        s, dev, _ = make([RuntimeError("a")] * 3)
        r = s.read()
        self.assertFalse(r.ok)
        self.assertEqual(r.values, {"temperature_c": None, "humidity_percent": None})
        self.assertEqual(dev.reads, 3)

    def test_none_values_count_as_failure(self):
        s, _, _ = make([(None, 50.0), (24.0, 50.0)])
        self.assertTrue(s.read().ok)
        s, _, _ = make([(None, None)] * 3)
        r = s.read()
        self.assertFalse(r.ok)
        self.assertEqual(r.values, {"temperature_c": None, "humidity_percent": None})

    def test_none_values_retry_sleeps_gap(self):
        s, _, sleeps = make([(None, None), (None, 50.0), (24.0, 50.0)])
        self.assertTrue(s.read().ok)
        self.assertEqual(sleeps, [0.25, 0.25])
        s, _, sleeps = make([(None, None)] * 3)
        s.read()
        self.assertEqual(sleeps, [0.25, 0.25])

    def test_other_exception_fails_immediately(self):
        s, dev, _ = make([OSError("gpio busy"), (24.0, 50.0)])
        r = s.read()
        self.assertFalse(r.ok)
        self.assertEqual(dev.reads, 1)
        self.assertIn("gpio busy", r.error)

    def test_close_only_exits_created_device(self):
        s, dev, _ = make([])
        s.close()
        self.assertTrue(dev.exited)
        DHT11Sensor(device=None).close()  # no device created, must not raise

    def test_device_construction_failure_is_failed_reading(self):
        s = DHT11Sensor()
        s._create_device = lambda: (_ for _ in ()).throw(ImportError("no adafruit_dht"))
        r = s.read()
        self.assertFalse(r.ok)
        self.assertIn("no adafruit_dht", r.error)


if __name__ == "__main__":
    unittest.main()
