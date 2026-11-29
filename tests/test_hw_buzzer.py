import threading
import time
import unittest

from backend.hardware.actuators.buzzer import PWMBuzzer


class FakeOutput:
    def __init__(self):
        self.writes = []
        self.closed = False
        self._value = 0.0

    @property
    def value(self):
        return self._value

    @value.setter
    def value(self, v):
        self._value = v
        self.writes.append((time.monotonic(), v))

    def close(self):
        self.closed = True

    def values(self):
        return [v for _, v in self.writes]


class PWMBuzzerTests(unittest.TestCase):
    def test_beep_is_non_blocking(self):
        out = FakeOutput()
        buz = PWMBuzzer(output=out)
        t0 = time.monotonic()
        self.assertTrue(buz.beep(2, 0.1, 0.1))
        self.assertLess(time.monotonic() - t0, 0.02)
        time.sleep(0.5)
        self.assertEqual(out.values(), [0.5, 0.0, 0.5, 0.0])
        buz.close()

    def test_count_is_clamped(self):
        out = FakeOutput()
        buz = PWMBuzzer(output=out)
        buz.beep(50, 0.02, 0.02)
        time.sleep(0.5)
        self.assertEqual(out.values().count(0.5), 5)
        buz.close()

    def test_overlapping_beep_dropped(self):
        out = FakeOutput()
        buz = PWMBuzzer(output=out)
        self.assertTrue(buz.beep(1, 0.2, 0.1))
        self.assertFalse(buz.beep())
        buz.close()

    def test_close_leaves_output_off(self):
        out = FakeOutput()
        buz = PWMBuzzer(output=out)
        buz.beep(3, 0.2, 0.2)
        time.sleep(0.05)
        buz.close()
        self.assertEqual(out.values()[-1], 0.0)
        self.assertTrue(out.closed)
        self.assertEqual([t for t in threading.enumerate() if t.name == "buzzer"], [])

    def test_beep_after_close_returns_false_and_writes_nothing(self):
        out = FakeOutput()
        buz = PWMBuzzer(output=out)
        buz.close()
        n = len(out.writes)
        self.assertFalse(buz.beep())
        time.sleep(0.05)
        self.assertEqual(len(out.writes), n)

    def test_off_alone_stops_worker_and_zeroes(self):
        out = FakeOutput()
        buz = PWMBuzzer(output=out)
        buz.beep(3, 0.2, 0.2)
        time.sleep(0.05)
        buz.off()
        self.assertEqual(out.values()[-1], 0.0)
        self.assertFalse(out.closed)
        self.assertEqual([t for t in threading.enumerate() if t.name == "buzzer"], [])


if __name__ == "__main__":
    unittest.main()
