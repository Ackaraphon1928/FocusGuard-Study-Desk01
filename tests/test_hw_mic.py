import unittest
from unittest import mock

import numpy as np

from backend.hardware.sensors.mic import I2SMicSensor, StreamRecorder, compute_dbfs, find_input_device


def sine(amp, n=48000, rate=48000, freq=1000):
    t = np.arange(n) / rate
    return amp * np.sin(2 * np.pi * freq * t)


class MicTests(unittest.TestCase):
    def test_full_scale_sine_is_about_minus_3_dbfs(self):
        s = np.stack([sine(1.0), sine(1.0)], axis=1)
        _, dbfs = compute_dbfs(s)
        self.assertAlmostEqual(dbfs, -3.01, delta=0.1)

    def test_silence_is_very_low_not_zero(self):
        rms, dbfs = compute_dbfs(np.zeros((48000, 2)))
        self.assertEqual(rms, 0.0)
        self.assertTrue(np.isfinite(dbfs))
        self.assertLess(dbfs, -150)
        self.assertAlmostEqual(dbfs, -180.0, places=1)

    def test_uses_stronger_channel_and_removes_dc(self):
        s = np.stack([np.full(48000, 0.5), sine(0.1)], axis=1)
        rms, _ = compute_dbfs(s)
        self.assertAlmostEqual(rms, 0.0707, delta=0.001)

    def test_find_input_device_matches_i2s_names(self):
        devs = [
            {"name": "HDA Intel", "max_input_channels": 2},
            {"name": "snd_rpi_i2s_card", "max_input_channels": 2},
        ]
        self.assertEqual(find_input_device(devs, None), 1)
        out_only = [
            {"name": "HDA Intel", "max_input_channels": 2},
            {"name": "snd_rpi_i2s_card", "max_input_channels": 0},
        ]
        self.assertIsNone(find_input_device(out_only, None))
        self.assertEqual(find_input_device(devs, "3"), 3)

    def test_record_failure_returns_error_reading(self):
        def boom(frames, rate, channels, device):
            raise RuntimeError("no device")

        r = I2SMicSensor(device=None, recorder=boom).read()
        self.assertFalse(r.ok)
        self.assertIn("no device", r.error)
        self.assertIsNone(r.values["noise_dbfs"])
        self.assertIsNone(r.values["noise_rms"])

    def test_auto_resolves_once_and_reads(self):
        calls = []

        def rec(frames, rate, channels, device):
            calls.append((frames, rate, channels, device))
            return np.stack([sine(0.5)] * 2, axis=1)

        lister_calls = []

        def lister():
            lister_calls.append(1)
            return [{"name": "googlevoicehat", "max_input_channels": 2}]

        m = I2SMicSensor(recorder=rec, device_lister=lister)
        r1, r2 = m.read(), m.read()
        self.assertTrue(r1.ok and r2.ok)
        self.assertEqual(len(lister_calls), 1)
        self.assertEqual(calls[0], (48000, 48000, 2, 0))
        self.assertEqual(r1.values["noise_rms"], round(0.5 / 2**0.5, 6))

    def test_default_pattern_matches_voicehat_and_sndrpi(self):
        for name in ("Google voiceHAT", "sndrpigooglevoi"):
            devs = [{"name": "HDA Intel", "max_input_channels": 2}, {"name": name, "max_input_channels": 2}]
            self.assertEqual(find_input_device(devs, None), 1, name)

    def test_unmatched_override_raises(self):
        devs = [{"name": "HDA Intel", "max_input_channels": 2}]
        with self.assertRaises(RuntimeError) as cm:
            find_input_device(devs, "nope")
        self.assertIn("MIC_DEVICE 'nope' matches no input device", str(cm.exception))
        with mock.patch.dict("os.environ", {"MIC_DEVICE": "nope"}):
            r = I2SMicSensor(recorder=lambda *a: np.zeros((10, 2)), device_lister=lambda: devs).read()
        self.assertFalse(r.ok)
        self.assertIn("matches no input device", r.error)

    def test_device_name_and_index_exposed(self):
        devs = [{"name": "HDA Intel", "max_input_channels": 2},
                {"name": "snd_rpi_i2s_card", "max_input_channels": 2}]
        m = I2SMicSensor(recorder=lambda *a: np.stack([sine(0.5)] * 2, axis=1), device_lister=lambda: devs)
        self.assertTrue(m.read().ok)
        self.assertEqual((m.device_name, m.device_index), ("snd_rpi_i2s_card", 1))

    def test_no_match_uses_default_and_warns_with_name(self):
        devs = [{"name": "HDA Intel", "max_input_channels": 2}]
        m = I2SMicSensor(recorder=lambda *a: np.stack([sine(0.5)] * 2, axis=1), device_lister=lambda: devs)
        fake_sd = mock.Mock()
        fake_sd.default.device = (0, 1)
        with mock.patch.dict("sys.modules", {"sounddevice": fake_sd}), \
                self.assertLogs("backend.hardware.sensors.mic", "WARNING") as cm:
            r = m.read()
        self.assertTrue(r.ok)
        self.assertIn("HDA Intel", cm.output[0])
        self.assertEqual(m.device_name, "HDA Intel")

    def test_empty_or_nan_recording_is_not_ok(self):
        for rec in (np.zeros((0, 2)), np.full((100, 2), np.nan)):
            r = I2SMicSensor(device=None, recorder=lambda *a, rec=rec: rec).read()
            self.assertFalse(r.ok)
            self.assertIsNone(r.values["noise_dbfs"])
            self.assertTrue(r.error)

    def test_low_frequency_drift_is_excluded(self):
        n = 48000
        drift = 0.05 * np.linspace(-1, 1, n) + 0.05 * np.sin(2 * np.pi * 3 * np.arange(n) / n)
        tone = sine(0.01)
        rms, _ = compute_dbfs(np.stack([drift + tone, np.zeros(n)], axis=1))
        self.assertAlmostEqual(rms, 0.01 / 2**0.5, delta=0.0005)
        _, dbfs = compute_dbfs(drift)
        self.assertLess(dbfs, -60)

    def test_tone_below_highpass_is_rejected(self):
        _, dbfs = compute_dbfs(sine(0.5, freq=20))
        self.assertLess(dbfs, -40)
        _, dbfs = compute_dbfs(sine(0.5, freq=20), highpass_hz=0)
        self.assertAlmostEqual(dbfs, -9.03, delta=0.1)


class FakeStream:
    def __init__(self, fail_at=None):
        self.reads = []
        self.started = self.stopped = self.closed = False
        self.fail_at = fail_at

    def start(self):
        self.started = True

    def read(self, frames):
        self.reads.append(frames)
        if self.fail_at is not None and len(self.reads) == self.fail_at:
            raise RuntimeError("stream broke")
        return np.zeros((frames, 2), dtype=np.float32), False

    def stop(self):
        self.stopped = True

    def close(self):
        self.closed = True


class StreamRecorderTests(unittest.TestCase):
    def setUp(self):
        self.streams = []
        self.fail_at = None
        fake_sd = mock.Mock()

        def make(**kw):
            s = FakeStream(self.fail_at)
            s.kw = kw
            self.streams.append(s)
            return s

        fake_sd.InputStream.side_effect = make
        patcher = mock.patch.dict("sys.modules", {"sounddevice": fake_sd})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_opens_once_settles_then_continues(self):
        rec = StreamRecorder(settle_s=0.5)
        a = rec(48000, 48000, 2, 0)
        rec(48000, 48000, 2, 0)
        self.assertEqual(len(self.streams), 1)
        s = self.streams[0]
        self.assertTrue(s.started)
        self.assertEqual(s.kw, {"samplerate": 48000, "channels": 2, "dtype": "float32", "device": 0})
        self.assertEqual(s.reads, [24000, 48000, 48000])  # settle discarded once
        self.assertEqual(a.shape, (48000, 2))

    def test_error_closes_and_next_read_reopens_and_resettles(self):
        self.fail_at = 2
        rec = StreamRecorder(settle_s=0.5)
        with self.assertRaises(RuntimeError):
            rec(48000, 48000, 2, 0)
        self.assertTrue(self.streams[0].closed)
        self.fail_at = None
        rec(48000, 48000, 2, 0)
        self.assertEqual(len(self.streams), 2)
        self.assertEqual(self.streams[1].reads, [24000, 48000])

    def test_param_change_reopens(self):
        rec = StreamRecorder(settle_s=0)
        rec(100, 48000, 2, 0)
        rec(100, 48000, 2, 1)
        self.assertEqual(len(self.streams), 2)
        self.assertTrue(self.streams[0].closed)

    def test_sensor_close_closes_stream(self):
        m = I2SMicSensor(device=0)
        self.assertTrue(m.read().ok)
        m.close()
        self.assertTrue(self.streams[0].stopped and self.streams[0].closed)
        m.close()  # idempotent


if __name__ == "__main__":
    unittest.main()
