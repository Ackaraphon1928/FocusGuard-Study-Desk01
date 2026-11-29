import tempfile
import unittest
from pathlib import Path
from unittest import mock

from backend.hardware import factory
from backend.hardware.fakes import LoggingBuzzer, LoggingServo, ScriptedFrameSource, UnavailableSensor
from backend.hardware.factory import Hardware, build_hardware, detect_profile
from backend.hardware.sensors.mic import I2SMicSensor
from backend.hardware_runtime import HardwareRuntime


class Closer:
    def __init__(self, log, name, fail=False):
        self.log, self.name, self.fail = log, name, fail

    def close(self):
        self.log.append(self.name)
        if self.fail:
            raise RuntimeError("boom")


class FactoryTests(unittest.TestCase):
    def test_laptop_profile_uses_stand_ins(self):
        hw = build_hardware("laptop", {}, skip={"camera", "mic"})
        self.assertEqual(hw.profile, "laptop")
        self.assertIsInstance(hw.frames, ScriptedFrameSource)
        self.assertIsInstance(hw.servo, LoggingServo)
        self.assertIsInstance(hw.buzzer, LoggingBuzzer)
        self.assertIsInstance(hw.sensors["dht11"], UnavailableSensor)
        self.assertIsInstance(hw.sensors["mic"], UnavailableSensor)

    def test_pi_buzzer_init_failure_lands_in_errors_and_falls_back(self):
        from backend.hardware.actuators.buzzer import PWMBuzzer

        def boom(self):
            raise ModuleNotFoundError("No module named 'gpiozero'")

        with mock.patch.object(PWMBuzzer, "open", boom), \
                mock.patch.object(factory, "HardwarePWMServo", LoggingServo), \
                self.assertLogs("backend.hardware.factory", "WARNING"):
            hw = build_hardware("pi", {}, skip={"camera"}, tolerant=True)
        self.assertIn("gpiozero", hw.errors["buzzer"])
        self.assertIsInstance(hw.buzzer, LoggingBuzzer)
        runtime = HardwareRuntime(hw, tracking=False)
        self.assertEqual(runtime.snapshot()["parts"]["buzzer"]["status"], "unavailable")
        self.assertIn("gpiozero", runtime.snapshot()["parts"]["buzzer"]["error"])

    def test_laptop_mic_is_default_device(self):
        hw = build_hardware("laptop", {}, skip={"camera"})
        self.assertIsInstance(hw.sensors["mic"], I2SMicSensor)

    def test_unknown_profile_rejected(self):
        with self.assertRaises(ValueError):
            build_hardware("toaster", {})

    def test_unknown_skip_rejected(self):
        with self.assertRaises(ValueError):
            build_hardware("laptop", {}, skip={"nope"})

    def test_skip_replaces_parts(self):
        hw = build_hardware("laptop", {}, skip={"camera", "servo", "buzzer", "dht11", "mic"})
        self.assertIsInstance(hw.frames, ScriptedFrameSource)
        self.assertIsInstance(hw.sensors["mic"], UnavailableSensor)

    def test_close_continues_after_one_failure(self):
        log = []
        hw = Hardware("laptop", Closer(log, "frames", True), Closer(log, "servo"),
                      Closer(log, "buzzer"), {"a": Closer(log, "a"), "b": Closer(log, "b")})
        with self.assertLogs("backend.hardware.factory", "WARNING"):
            hw.close()
        self.assertEqual(log, ["frames", "servo", "buzzer", "a", "b"])

    def test_bad_env_names_variable(self):
        with self.assertRaisesRegex(ValueError, "CAMERA_INDEX"):
            build_hardware("laptop", {"CAMERA_INDEX": "x"}, skip={"camera"})
        with self.assertRaisesRegex(ValueError, "SERVO_NEUTRAL_TRIM"):
            build_hardware("pi", {"SERVO_NEUTRAL_TRIM": "x"})

    def test_tolerant_build_records_errors(self):
        with mock.patch.object(factory, "HardwarePWMServo", side_effect=PermissionError("pwm")):
            hw = build_hardware("pi", {}, skip={"camera", "buzzer", "dht11", "mic"}, tolerant=True)
        self.assertEqual(hw.errors, {"servo": "pwm"})
        self.assertIsInstance(hw.servo, LoggingServo)

    def test_detect_profile(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "model"
            f.write_text("Raspberry Pi 5 Model B\x00")
            self.assertEqual(detect_profile({}, f), "pi")
            f.write_text("Some PC")
            self.assertEqual(detect_profile({}, f), "laptop")
            self.assertEqual(detect_profile({}, Path(d) / "missing"), "laptop")
            self.assertEqual(detect_profile({"HARDWARE_PROFILE": "pi"}, f), "pi")

    def test_pi_profile_wires_real_classes(self):
        names = ["PiCameraSource", "HardwarePWMServo", "PWMBuzzer", "DHT11Sensor", "I2SMicSensor"]
        with mock.patch.multiple(factory, **{n: mock.DEFAULT for n in names}) as m:
            env = {"SERVO_NEUTRAL_TRIM": "0.02", "CAMERA_WIDTH": "320", "CAMERA_HEIGHT": "240"}
            hw = build_hardware("pi", env)
        m["PiCameraSource"].assert_called_once_with(width=320, height=240, rotate=0, full_fov=True,
                                                         sensor_mode=None)
        m["HardwarePWMServo"].assert_called_once_with(neutral_trim=0.02)
        m["PWMBuzzer"].assert_called_once_with()
        m["DHT11Sensor"].assert_called_once_with()
        m["I2SMicSensor"].assert_called_once_with("auto")
        self.assertIs(hw.frames, m["PiCameraSource"].return_value)
        self.assertIs(hw.sensors["mic"], m["I2SMicSensor"].return_value)

    def test_camera_options_passed_through(self):
        with mock.patch.multiple(factory, PiCameraSource=mock.DEFAULT, HardwarePWMServo=mock.DEFAULT,
                                 PWMBuzzer=mock.DEFAULT, DHT11Sensor=mock.DEFAULT,
                                 I2SMicSensor=mock.DEFAULT) as m:
            build_hardware("pi", {"CAMERA_ROTATE": "180", "CAMERA_FULL_FOV": "0"})
        m["PiCameraSource"].assert_called_once_with(width=640, height=480, rotate=180, full_fov=False,
                                                         sensor_mode=None)

    def test_sensor_mode_env(self):
        with mock.patch.multiple(factory, PiCameraSource=mock.DEFAULT, HardwarePWMServo=mock.DEFAULT,
                                 PWMBuzzer=mock.DEFAULT, DHT11Sensor=mock.DEFAULT,
                                 I2SMicSensor=mock.DEFAULT) as m:
            build_hardware("pi", {"CAMERA_SENSOR_MODE": "2304x1296"})
        self.assertEqual(m["PiCameraSource"].call_args.kwargs["sensor_mode"], (2304, 1296))
        for bad in ("abc", "1x", "0x5", "1x2x3"):
            with self.assertRaisesRegex(ValueError, "CAMERA_SENSOR_MODE"):
                build_hardware("pi", {"CAMERA_SENSOR_MODE": bad}, skip={"camera"})

    def test_laptop_camera_gets_rotate(self):
        with mock.patch.object(factory, "OpenCVCameraSource") as cam:
            build_hardware("laptop", {"CAMERA_ROTATE": "180"}, skip={"mic"})
        cam.assert_called_once_with(0, width=640, height=480, rotate=180)

    def test_bad_camera_rotate_rejected(self):
        with self.assertRaisesRegex(ValueError, "CAMERA_ROTATE must be 0 or 180"):
            build_hardware("laptop", {"CAMERA_ROTATE": "90"}, skip={"camera"})
        with self.assertRaisesRegex(ValueError, "CAMERA_FULL_FOV"):
            build_hardware("pi", {"CAMERA_FULL_FOV": "2"}, skip={"camera"})

    def test_build_failure_closes_built_parts(self):
        cam = mock.Mock()
        with mock.patch.multiple(factory, PiCameraSource=mock.Mock(return_value=cam),
                                 HardwarePWMServo=mock.Mock(side_effect=OSError("no pwm"))):
            with self.assertRaises(OSError):
                build_hardware("pi", {})
        cam.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
