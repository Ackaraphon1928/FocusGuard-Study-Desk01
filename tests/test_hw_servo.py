import os
import tempfile
import unittest
from dataclasses import replace
from unittest import mock

from backend.hardware.actuators.servo import HardwarePWMServo, find_pwm_chip
from backend.hardware.interfaces import PanCalibration, PanMove


class Handle:
    def __init__(self, delay, fn):
        self.delay = delay
        self.fn = fn
        self.cancelled = False

    def cancel(self):
        self.cancelled = True


class ServoTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name
        chip = os.path.join(self.root, "pwmchip0")
        os.makedirs(chip)
        open(os.path.join(chip, "export"), "w").close()
        dev = os.path.join(self.root, "1f00098000.pwm")
        os.makedirs(dev)
        os.symlink(dev, os.path.join(chip, "device"))
        self.pwm = os.path.join(chip, "pwm1")
        os.makedirs(self.pwm)
        for name in ("period", "duty_cycle", "enable"):
            open(os.path.join(self.pwm, name), "w").close()
        self.handles = []
        self.now = 100.0

    def schedule(self, delay, fn):
        h = Handle(delay, fn)
        self.handles.append(h)
        return h

    def make(self, **kw):
        return HardwarePWMServo(
            sysfs_root=self.root, schedule=self.schedule, clock=lambda: self.now, **kw
        )

    def read(self, name):
        with open(os.path.join(self.pwm, name)) as f:
            return f.read()

    def tick(self):
        handle = self.handles[-1]
        self.now += handle.delay
        handle.fn()

    def move(self, distance=0.5):
        return PanMove(0.08, distance, self.now, self.now + 0.085,
                       PanCalibration(0.04, 0.5, 1.5, 0.03), False)

    def test_init_writes_50hz_period_and_disables(self):
        self.make()
        self.assertEqual(self.read("period"), "20000000")
        self.assertEqual(self.read("enable"), "0")

    def test_duty_mapping(self):
        s = self.make()
        self.assertEqual(s.duty_ns(0), 1500000)
        self.assertEqual(s.duty_ns(1), 2500000)
        self.assertEqual(s.duty_ns(-2), 500000)

    def test_pulse_is_non_blocking_and_schedules_brake(self):
        s = self.make()
        s.pulse(0.08, 0.05)
        self.assertEqual(self.read("duty_cycle"), "1580000")
        self.assertEqual(self.read("enable"), "1")
        self.assertEqual(len(self.handles), 1)
        self.assertEqual(self.handles[0].delay, 0.05)
        self.assertAlmostEqual(s.busy_until, 100.05)
        self.handles[0].fn()
        self.assertEqual(self.read("duty_cycle"), "1500000")
        self.assertEqual(self.read("enable"), "1")

    def test_close_during_pulse_disables_pwm(self):
        s = self.make()
        s.pulse(0.08, 0.05)
        s.close()
        self.assertTrue(self.handles[0].cancelled)
        self.assertEqual(self.read("enable"), "0")

    def test_stale_brake_does_not_overwrite_newer_pulse(self):
        s = self.make()
        s.pulse(0.08, 0.05)
        s.pulse(-0.08, 0.05)
        self.assertTrue(self.handles[0].cancelled)
        self.handles[0].fn()  # stale timer fires anyway
        self.assertEqual(self.read("duty_cycle"), "1420000")

    def test_same_direction_renewal_keeps_pwm_active_until_timeout(self):
        s = self.make()
        s.pulse(0.04, 0.085)
        self.now += 0.06
        s.pulse(0.05, 0.085)
        self.handles[0].fn()
        self.assertEqual(self.read("enable"), "1")
        self.assertEqual(self.read("duty_cycle"), "1550000")
        self.now = s.busy_until
        self.handles[1].fn()
        self.assertEqual(self.read("duty_cycle"), "1500000")

    def test_trajectory_replans_without_restarting_ramp_then_brakes_on_timeout(self):
        s = self.make()
        command = self.move()
        s.move(command)
        initial_duty = int(self.read("duty_cycle"))
        self.tick()
        ramp_duty = int(self.read("duty_cycle"))
        pending = self.handles[-1]
        s.move(replace(self.move(0.42), renew=True))
        self.assertIs(self.handles[-1], pending)
        self.assertEqual(int(self.read("duty_cycle")), ramp_duty)
        self.tick()
        self.assertGreater(int(self.read("duty_cycle")), ramp_duty)
        self.assertGreater(ramp_duty, initial_duty)
        self.assertEqual(self.read("enable"), "1")
        deadline = s.busy_until
        while self.now < deadline:
            self.tick()
        self.assertAlmostEqual(self.now, deadline)
        self.assertEqual(self.read("duty_cycle"), "1500000")
        s.move(replace(self.move(), renew=True))
        self.assertEqual(self.read("duty_cycle"), "1500000")

    def test_trajectory_compensates_for_motion_after_capture(self):
        s = self.make()
        s.move(self.move())
        self.tick()
        pending = self.handles[-1]
        s.move(replace(self.move(0.046), captured_at=self.now - 0.015, renew=True))
        self.assertEqual(self.read("duty_cycle"), "1500000")
        self.assertEqual(s.busy_until, self.now)
        s.move(self.move())
        pending.fn()
        self.assertGreater(int(self.read("duty_cycle")), 1500000)

    def test_new_distance_slows_trajectory_before_neutral(self):
        s = self.make()
        s.move(self.move())
        self.tick()
        self.tick()
        high = int(self.read("duty_cycle"))
        s.move(replace(self.move(0.063), renew=True))
        self.tick()
        low = int(self.read("duty_cycle"))
        self.assertGreater(low, 1500000)
        self.assertLess(low, high)
        while self.now < s.busy_until:
            self.tick()
        self.assertEqual(self.read("duty_cycle"), "1500000")

    def test_expired_trajectory_cannot_be_renewed_before_callback_runs(self):
        s = self.make()
        s.move(self.move())
        pending = self.handles[-1]
        self.now += 0.09
        s.move(replace(self.move(), renew=True))
        pending.fn()
        self.assertEqual(self.read("duty_cycle"), "1500000")

    def test_stale_brake_after_close_does_nothing(self):
        s = self.make()
        s.pulse(0.08, 0.05)
        s.close()
        self.handles[0].fn()
        self.assertEqual(self.read("enable"), "0")
        s.pulse(0.08, 0.05)
        s.brake()
        s.release()
        self.assertEqual(len(self.handles), 1)
        self.assertEqual(self.read("enable"), "0")

    def test_release_and_brake_clamp_busy_until(self):
        s = self.make()
        self.assertEqual(s.busy_until, 0.0)
        s.pulse(0.08, 5.0)
        s.brake()
        self.assertEqual(s.busy_until, 100.0)

    def test_neutral_trim(self):
        s = self.make(neutral_trim=0.02)
        s.pulse(0.08, 0.05)
        self.assertEqual(self.read("duty_cycle"), "1600000")
        s.brake()
        self.assertEqual(self.read("duty_cycle"), "1520000")

    def test_missing_chip_error_mentions_overlay(self):
        with tempfile.TemporaryDirectory() as empty:
            with self.assertRaises(RuntimeError) as cm:
                find_pwm_chip(empty)
            self.assertIn("dtoverlay=pwm,pin=13,func=4", str(cm.exception))

    def test_export_timeout_raises(self):
        import shutil

        shutil.rmtree(self.pwm)
        with mock.patch("backend.hardware.actuators.servo.time.sleep"):
            with self.assertRaises(RuntimeError) as cm:
                self.make()
        self.assertIn("pwm1", str(cm.exception))

    def test_post_export_permission_error_is_retried(self):
        real = HardwarePWMServo._write
        denied = []

        def flaky(self, attr, data):
            if attr == "period" and len(denied) < 2:
                denied.append(attr)
                raise PermissionError("udev not done")
            real(self, attr, data)

        with mock.patch.object(HardwarePWMServo, "_write", flaky), \
                mock.patch("backend.hardware.actuators.servo.time.sleep") as sleep:
            self.make()
        self.assertEqual(len(denied), 2)
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(self.read("period"), "20000000")

    def test_persistent_post_export_permission_error_is_raised(self):
        def deny(self, attr, data):
            raise PermissionError("never")

        with mock.patch.object(HardwarePWMServo, "_write", deny), \
                mock.patch("backend.hardware.actuators.servo.time.sleep"):
            with self.assertRaises(PermissionError):
                self.make()

    def test_schedule_failure_disables_and_propagates(self):
        def boom(delay, fn):
            raise RuntimeError("can't start new thread")

        s = HardwarePWMServo(sysfs_root=self.root, schedule=boom, clock=lambda: self.now)
        with self.assertRaises(RuntimeError):
            s.pulse(0.08, 0.05)
        self.assertEqual(self.read("enable"), "0")

    def test_scheduled_brake_write_failure_disables(self):
        s = self.make()
        s.pulse(0.08, 0.05)
        real = s._write

        def flaky(attr, data):
            if attr == "duty_cycle":
                raise OSError("io")
            real(attr, data)

        s._write = flaky
        self.handles[0].fn()
        self.assertEqual(self.read("enable"), "0")

    def test_manual_brake_write_failure_disables(self):
        s = self.make()
        s.pulse(0.08, 0.25)
        with mock.patch.object(s, "_brake_locked", side_effect=OSError("io")):
            with self.assertRaises(OSError):
                s.brake()
        self.assertEqual(self.read("enable"), "0")

    def test_permission_error_propagates(self):
        s = self.make()

        def deny(attr, data):
            if attr == "duty_cycle":
                raise PermissionError("no")

        s._write = deny
        with self.assertRaises(PermissionError):
            s.pulse(0.08, 0.05)

    def test_close_twice_is_harmless(self):
        s = self.make()
        s.close()
        s.close()
        self.assertEqual(self.read("enable"), "0")

    def test_second_pulse_brake_returns_to_neutral(self):
        s = self.make()
        s.pulse(0.08, 0.05)
        s.pulse(-0.08, 0.05)
        self.handles[1].fn()
        self.assertEqual(self.read("duty_cycle"), "1500000")

if __name__ == "__main__":
    unittest.main()
