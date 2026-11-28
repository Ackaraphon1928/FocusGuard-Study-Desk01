import logging
import unittest
from unittest import mock

import numpy as np

from backend.hardware.camera.opencv import OpenCVCameraSource
from backend.hardware.camera.picamera import PiCameraSource, choose_full_fov_mode, full_fov_size


class FakeRequest:
    def __init__(self, array=None, metadata=None, fail=False):
        self.array = array
        self.metadata = metadata if metadata is not None else {}
        self.fail = fail
        self.released = False

    def make_array(self, name):
        if self.fail:
            raise RuntimeError("boom")
        return self.array

    def get_metadata(self):
        return self.metadata

    def release(self):
        self.released = True


class FakeCamera:
    def __init__(self, request, fail_start=False):
        self.fail_start = fail_start
        self.config_kwargs = None
        self.request = request
        self.stopped = False
        self.closed = False
        self.sensor_modes = []

    def create_video_configuration(self, **kw):
        self.config_kwargs = kw
        return "cfg"

    def configure(self, cfg):
        self.cfg = cfg

    def start(self):
        if self.fail_start:
            raise RuntimeError("start failed")

    def capture_request(self):
        return self.request

    def stop(self):
        self.stopped = True

    def close(self):
        self.closed = True


def make_source(request):
    return PiCameraSource(camera=FakeCamera(request), clock=lambda: 5.0)


class PiCameraTests(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def test_picamera_frame_has_rgb_and_lux(self):
        req = FakeRequest(np.array([[[1, 2, 3]]], dtype=np.uint8), {"Lux": 123.4})
        frame = make_source(req).read()
        self.assertEqual(frame.image.tolist(), [[[3, 2, 1]]])
        self.assertEqual(frame.lux_estimate, 123.4)
        self.assertEqual(frame.captured_at, 5.0)
        self.assertTrue(frame.image.flags["C_CONTIGUOUS"])
        self.assertFalse(np.shares_memory(frame.image, req.array))
        self.assertTrue(req.released)

    def test_picamera_missing_or_nan_lux_is_none(self):
        for meta in ({}, {"Lux": float("nan")}, {"Lux": float("inf")}, {"Lux": -1.0}, {"Lux": "x"}):
            req = FakeRequest(np.zeros((1, 1, 3), dtype=np.uint8), meta)
            self.assertIsNone(make_source(req).read().lux_estimate, meta)

    def test_picamera_error_releases_and_returns_none(self):
        req = FakeRequest(fail=True)
        self.assertIsNone(make_source(req).read())
        self.assertTrue(req.released)

    def test_release_failure_does_not_escape_read(self):
        req = FakeRequest(np.zeros((1, 1, 3), dtype=np.uint8))
        req.release = mock.Mock(side_effect=RuntimeError("release"))
        self.assertIsNotNone(make_source(req).read())

    def _open(self, cam):
        fake_mod = mock.Mock()
        fake_mod.Picamera2 = lambda: cam
        with mock.patch.dict("sys.modules", {"picamera2": fake_mod}):
            return PiCameraSource(width=320, height=240)

    def test_configuration_requests_fresh_frames(self):
        cam = FakeCamera(None)
        self._open(cam)
        self.assertEqual(cam.config_kwargs, {"main": {"size": (320, 240), "format": "RGB888"},
                                             "queue": False, "buffer_count": 2})

    def test_start_failure_closes_camera_and_reraises(self):
        cam = FakeCamera(None, fail_start=True)
        with self.assertRaises(RuntimeError):
            self._open(cam)
        self.assertTrue(cam.closed)

    def test_picamera_close_stops_and_closes(self):
        cam = FakeCamera(None)
        PiCameraSource(camera=cam).close()
        self.assertTrue(cam.stopped and cam.closed)


IMX708 = [
    {"size": (1536, 864), "bit_depth": 10, "crop_limits": (768, 432, 3072, 1728)},
    {"size": (2304, 1296), "bit_depth": 10, "crop_limits": (0, 0, 4608, 2592)},
    {"size": (4608, 2592), "bit_depth": 10, "crop_limits": (0, 0, 4608, 2592)},
]
IMX219 = [
    {"size": (640, 480), "bit_depth": 10, "crop_limits": (1000, 752, 1280, 960)},
    {"size": (1640, 1232), "bit_depth": 10, "crop_limits": (0, 0, 3280, 2464)},
    {"size": (3280, 2464), "bit_depth": 10, "crop_limits": (0, 0, 3280, 2464)},
]


class FullFovTests(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def test_choose_mode(self):
        self.assertEqual(choose_full_fov_mode(IMX708, 640)["size"], (2304, 1296))
        self.assertEqual(choose_full_fov_mode(IMX219, 640)["size"], (1640, 1232))
        self.assertEqual(choose_full_fov_mode(IMX708, 9999)["size"], (4608, 2592))
        self.assertIsNone(choose_full_fov_mode([], 640))
        self.assertIsNone(choose_full_fov_mode([{"size": (1, 1)}], 640))
        self.assertIsNone(choose_full_fov_mode(None, 640))

    def test_choose_mode_with_junk_crop(self):
        j = (65535, 65535, 65535, 65535)
        modes = [{"size": sz, "bit_depth": 10, "crop_limits": j}
                 for sz in ((1536, 864), (2304, 1296), (4608, 2592))]
        self.assertEqual(choose_full_fov_mode(modes, 640)["size"], (2304, 1296))
        self.assertEqual(choose_full_fov_mode(modes[:1] + modes[2:] , 640)["size"], (4608, 2592))
        mixed = IMX708[:2] + [{"size": (4608, 2592), "bit_depth": 10}]
        self.assertEqual(choose_full_fov_mode(mixed, 640)["size"], (2304, 1296))
        self.assertEqual(full_fov_size(modes[1], 640), (640, 360))

    def test_sensor_mode_override(self):
        cam = FakeCamera(None)
        cam.sensor_modes = IMX708
        self._open(cam, sensor_mode=(4608, 2592))
        self.assertEqual(cam.config_kwargs["sensor"]["output_size"], (4608, 2592))
        cam = FakeCamera(None)
        cam.sensor_modes = IMX708
        with self.assertRaisesRegex(ValueError, "1536x864, 2304x1296, 4608x2592"):
            self._open(cam, sensor_mode=(1, 2))
        self.assertTrue(cam.closed)
        cam = FakeCamera(None)
        cam.sensor_modes = IMX708
        self._open(cam, sensor_mode=(1, 2), full_fov=False)
        self.assertNotIn("sensor", cam.config_kwargs)

    def test_full_fov_size(self):
        self.assertEqual(full_fov_size(IMX708[1], 640), (640, 360))
        self.assertEqual(full_fov_size(IMX219[1], 640), (640, 480))
        self.assertEqual(full_fov_size({"crop_limits": (0, 0, 1000, 333)}, 100), (100, 34))

    def _open(self, cam, **kw):
        fake_mod = mock.Mock()
        fake_mod.Picamera2 = lambda: cam
        with mock.patch.dict("sys.modules", {"picamera2": fake_mod}):
            return PiCameraSource(width=640, height=480, **kw)

    def test_full_fov_config(self):
        cam = FakeCamera(None)
        cam.sensor_modes = IMX708
        self._open(cam)
        self.assertEqual(cam.config_kwargs["sensor"],
                         {"output_size": (2304, 1296), "bit_depth": 10})
        self.assertEqual(cam.config_kwargs["main"], {"size": (640, 360), "format": "RGB888"})
        self.assertNotIn("transform", cam.config_kwargs)

    def test_full_fov_off_ignores_modes(self):
        cam = FakeCamera(None)
        cam.sensor_modes = IMX708
        self._open(cam, full_fov=False)
        self.assertNotIn("sensor", cam.config_kwargs)
        self.assertEqual(cam.config_kwargs["main"]["size"], (640, 480))

    def test_sensor_modes_failure_falls_back(self):
        class Broken(FakeCamera):
            @property
            def sensor_modes(self):
                raise RuntimeError("no modes")

            @sensor_modes.setter
            def sensor_modes(self, value):
                pass

        cam = Broken(None)
        self._open(cam)
        self.assertNotIn("sensor", cam.config_kwargs)
        self.assertEqual(cam.config_kwargs["main"]["size"], (640, 480))

    def test_rotate_180_builds_transform(self):
        cam = FakeCamera(None)
        factory = mock.Mock(return_value="T")
        self._open(cam, rotate=180, full_fov=False, transform_factory=factory)
        factory.assert_called_once_with(hflip=1, vflip=1)
        self.assertEqual(cam.config_kwargs["transform"], "T")

    def test_rotate_0_has_no_transform(self):
        cam = FakeCamera(None)
        factory = mock.Mock()
        self._open(cam, transform_factory=factory)
        factory.assert_not_called()
        self.assertNotIn("transform", cam.config_kwargs)


class FakeCapture:
    def __init__(self, ok, frame):
        self.ok, self.frame = ok, frame
        self.props = {}
        self.released = False

    def set(self, prop, value):
        self.props[prop] = value

    def read(self):
        return self.ok, self.frame

    def release(self):
        self.released = True


class OpenCVTests(unittest.TestCase):
    def test_opencv_failed_read_returns_none(self):
        self.assertIsNone(OpenCVCameraSource(capture=FakeCapture(False, None)).read())
        self.assertIsNone(OpenCVCameraSource(capture=FakeCapture(True, None)).read())

    def test_opencv_converts_bgr_to_rgb(self):
        cap = FakeCapture(True, np.array([[[1, 2, 3]]], dtype=np.uint8))
        frame = OpenCVCameraSource(capture=cap).read()
        self.assertEqual(frame.image.tolist(), [[[3, 2, 1]]])
        self.assertIsNone(frame.lux_estimate)
        self.assertTrue(frame.image.flags["C_CONTIGUOUS"])
        self.assertEqual(len(cap.props), 2)

    def test_opencv_rotate_180_flips_both_axes(self):
        img = np.arange(12, dtype=np.uint8).reshape(2, 2, 3)
        frame = OpenCVCameraSource(capture=FakeCapture(True, img), rotate=180).read()
        self.assertEqual(frame.image.tolist(), img[..., ::-1][::-1, ::-1].tolist())
        self.assertTrue(frame.image.flags["C_CONTIGUOUS"])

    def test_opencv_close_releases(self):
        cap = FakeCapture(True, None)
        OpenCVCameraSource(capture=cap).close()
        self.assertTrue(cap.released)


if __name__ == "__main__":
    unittest.main()
