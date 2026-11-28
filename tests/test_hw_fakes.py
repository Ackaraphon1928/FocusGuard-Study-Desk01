import unittest

from backend.hardware.fakes import LoggingBuzzer, LoggingServo, ScriptedFrameSource, UnavailableSensor
from backend.hardware.interfaces import Frame


class FakesTests(unittest.TestCase):
    def test_servo_busy_until_and_angle(self):
        servo = LoggingServo(clock=lambda: 10.0)
        self.assertEqual(servo.busy_until, 0.0)
        servo.pulse(0.08, 0.5)
        servo.pulse(-0.04, 0.5)
        self.assertEqual(servo.busy_until, 10.5)
        self.assertAlmostEqual(servo.estimated_angle_deg, (0.08 * 0.5 - 0.04 * 0.5) * 360)
        servo.brake()
        servo.close()
        self.assertEqual(servo.calls[-2:], [("brake",), ("release",)])

    def test_buzzer_records(self):
        b = LoggingBuzzer()
        self.assertTrue(b.beep(2))
        b.off()
        b.close()
        self.assertEqual(b.calls, [("beep", 2, 0.15, 0.10), ("off",), ("close",)])

    def test_unavailable_sensor(self):
        s = UnavailableSensor("dht", clock=lambda: 3.0)
        r = s.read()
        self.assertEqual((r.values, r.captured_at, r.ok, r.error), ({}, 3.0, False, "not present in this profile"))
        self.assertEqual(s.min_interval_s, 1.0)

    def test_scripted_frame_source_exhaustion(self):
        f = Frame(image=None, captured_at=1.0, lux_estimate=None)
        src = ScriptedFrameSource([f, None])
        self.assertIs(src.read(), f)
        self.assertIsNone(src.read())
        self.assertIsNone(src.read())
        src.close()
        self.assertTrue(src.closed)


if __name__ == "__main__":
    unittest.main()
