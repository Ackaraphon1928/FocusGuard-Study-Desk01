"""The local vision worker reads FrameSource frames and drives the pan tracker; no real device is opened."""
from __future__ import annotations

from pathlib import Path
from threading import Event
import time
import unittest
from unittest.mock import Mock, patch

import numpy as np

from backend.hardware.fakes import LoggingServo
from backend.hardware.interfaces import Frame
from backend.vision import service
from backend.vision.pan_subject import tracking_error
from backend.vision.service import LocalVisionService
from backend.vision.tracker import PanTracker, TrackerOutput
from backend.vision.contract import PosturePrediction


def eventually(predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        Event().wait(.01)
    raise AssertionError("Timed out waiting for the vision worker")


class Source:
    """FrameSource fake: `misses` leading None reads, then frames (or None forever when `failing`)."""

    def __init__(self, *, misses=0, failing=False, lux=300.0, last_error=None):
        self.misses, self.failing, self.lux = misses, failing, lux
        self.last_error = last_error
        self.reads = 0
        self.closed = 0

    def read(self):
        self.reads += 1
        time.sleep(.005)
        if self.failing or self.reads <= self.misses:
            return None
        return Frame(np.zeros((48, 64, 3), np.uint8), time.monotonic(), self.lux)

    def close(self):
        self.closed += 1


def pose_at(center_x):
    """A pose whose four torso landmarks sit at `center_x`."""
    point = {"x": center_x, "y": .5, "visibility": .99}
    return [dict(point) for _ in range(25)]


class Inference:
    def __init__(self, poses):
        self.poses = poses
        self.frames = []

    def detect(self, rgb, timestamp_ms):
        self.frames.append(rgb)
        return {"landmarks": self.poses, "worldLandmarks": []}

    def close(self):
        pass


class Classifier:
    subject_index = 0
    instances = []

    def __init__(self, *, view="front"):
        self.updates = 0
        Classifier.instances.append(self)

    def update(self, frame):
        self.updates += 1
        return {"posture": "GOOD", "candidate": "GOOD", "personDetected": True, "confidence": .94,
                "geometry": {"trackingMode": "upper_body"}, "reason": "tracking_upper_body",
                "calibration": {"status": "ready", "frames": 30, "required": 30},
                "subject": {"index": Classifier.subject_index, "ambiguous": False,
                            "detected": len(frame["landmarks"]), "reason": "single_person"}}

    def start_calibration(self):
        pass

    def set_view(self, view):
        pass


class StubTracker:
    def __init__(self, output):
        self.output, self.errors, self.resets = output, [], 0

    def update(self, error, now):
        self.errors.append(error)
        return self.output

    def reset(self):
        self.resets += 1


class VisionTrackingTests(unittest.TestCase):
    def setUp(self):
        Classifier.instances, Classifier.subject_index = [], 0
        for patcher in (patch("backend.vision.service.ensure_model", return_value=Path("verified.task")),
                        patch("backend.vision.service.PostureClassifier", side_effect=Classifier),
                        patch.dict("os.environ", {"VISION_DELEGATE": "cpu", "CALIBRATION_FILE": ""})):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.metadata = []
        self.services = []

    def make(self, source, poses=None, *, tracker=None, servo=None, profile="laptop"):
        inference = Inference(poses if poses is not None else [pose_at(.5)])
        vision = LocalVisionService(self.metadata.append, camera_factory=Mock(return_value=source),
                                    inference_factory=Mock(return_value=inference), profile=profile,
                                    tracker=tracker, servo=servo)
        self.addCleanup(vision.close)
        return vision, inference

    def native(self):
        return [item for item in self.metadata if item["vision_available"]]

    def classifier_updates(self):
        return sum(item.updates for item in Classifier.instances)

    def test_moving_camera_skips_classifier_and_reports_unknown(self):
        servo = LoggingServo()
        servo.busy_until = time.monotonic() + 600  # the servo reports a pulse in flight
        vision, _ = self.make(Source(), tracker=PanTracker(), servo=servo, profile="pi")
        vision.start()
        eventually(lambda: len(self.native()) >= 1)
        eventually(lambda: vision.snapshot()["frames"] >= 3)
        vision.stop()
        self.assertEqual(self.classifier_updates(), 0)
        for item in self.native():
            self.assertEqual((item["posture"], item["camera_moving"], item["lux_estimate"]), ("UNKNOWN", True, None))

    def test_snapshot_exposes_tracker_state_while_running_and_clears_it_after_stop(self):
        vision, _ = self.make(Source(), tracker=StubTracker(TrackerOutput("CENTERED", "none")), servo=LoggingServo(), profile="pi")
        self.assertIsNone(vision.snapshot()["trackerState"])
        vision.start()
        eventually(lambda: vision.snapshot()["trackerState"] == "CENTERED")
        self.assertIs(vision.snapshot()["cameraMoving"], False)
        vision.stop()
        eventually(lambda: vision.snapshot()["trackerState"] is None)
        self.assertIs(vision.snapshot()["cameraMoving"], False)

    def test_tracker_moving_output_stops_classification_after_the_pulse_frame(self):
        output = TrackerOutput("SETTLING", "none", camera_moving=True)
        vision, _ = self.make(Source(), tracker=StubTracker(output), servo=LoggingServo(), profile="pi")
        vision.start()
        eventually(lambda: vision.snapshot()["frames"] >= 4)
        vision.stop()
        # Only the first frame is classified: the tracker has not reported motion before it.
        self.assertEqual(self.classifier_updates(), 1)
        for item in self.native():
            self.assertEqual((item["posture"], item["camera_moving"], item["tracker_state"], item["lux_estimate"]),
                             ("UNKNOWN", True, "SETTLING", None))

    def test_still_camera_reports_classifier_posture_lux_and_tracker_state(self):
        output = TrackerOutput("CENTERED", "none")
        vision, _ = self.make(Source(lux=320.0), tracker=StubTracker(output), servo=LoggingServo(), profile="pi")
        vision.start()
        eventually(lambda: len(self.native()) >= 1)
        vision.stop()
        item = self.native()[0]
        self.assertEqual((item["posture"], item["camera_moving"], item["tracker_state"], item["lux_estimate"]),
                         ("GOOD", False, "CENTERED", 320.0))

    def test_tracker_receives_classifier_subject(self):
        Classifier.subject_index = 1
        tracker = StubTracker(TrackerOutput("CENTERED", "none"))
        vision, _ = self.make(Source(), [pose_at(.2), pose_at(.8)], tracker=tracker, servo=LoggingServo(), profile="pi")
        vision.start()
        eventually(lambda: len(tracker.errors) >= 2)
        vision.stop()
        self.assertTrue(all(error == tracking_error(.8) for error in tracker.errors))

    def test_tracker_falls_back_to_largest_pose_without_a_classifier_subject(self):
        Classifier.subject_index = None
        tracker = StubTracker(TrackerOutput("CENTERED", "none"))
        vision, _ = self.make(Source(), [pose_at(.5)], tracker=tracker, servo=LoggingServo(), profile="pi")
        vision.start()
        eventually(lambda: len(tracker.errors) >= 1)
        vision.stop()
        self.assertEqual(tracker.errors[0], tracking_error(.5))

    def test_tracker_actions_reach_the_servo(self):
        servo = Mock()
        servo.busy_until = 0.0
        for action, expected in (("pulse", ("pulse", .08, .05)), ("brake", ("brake",)), ("release", ("release",))):
            with self.subTest(action=action):
                servo.reset_mock()
                tracker = StubTracker(TrackerOutput("TRACKING", action, speed=.08, seconds=.05))
                vision, _ = self.make(Source(), tracker=tracker, servo=servo, profile="pi")
                vision.start()
                eventually(lambda: servo.method_calls)
                vision.stop()
                self.assertEqual(servo.method_calls[0][0], expected[0])
                self.assertEqual(servo.method_calls[0].args, expected[1:])

    def test_model_without_geometry_runs_with_tracking_disabled(self):
        class WholeFrameModel:
            name = "whole-frame"
            capabilities = frozenset()

            def __init__(self):
                self.closed = False

            def predict(self, frame):
                return PosturePrediction("GOOD", .9, True, 1, None, None, False, self.name)

            def close(self):
                self.closed = True

        model = WholeFrameModel()
        servo, tracker = LoggingServo(), StubTracker(TrackerOutput("CENTERED", "none"))
        vision = LocalVisionService(self.metadata.append, camera_factory=Mock(return_value=Source()),
                                    model_factory=lambda name, view, delegate: model,
                                    tracker=tracker, servo=servo)
        self.addCleanup(vision.close)
        with self.assertLogs("focusguard.vision", level="INFO") as logs:
            vision.start()
            eventually(lambda: vision.snapshot()["frames"] >= 2)
            self.assertIsNone(vision.snapshot()["trackerState"])
            vision.stop()
        self.assertTrue(any("pan tracking off" in line and "whole-frame" in line for line in logs.output))
        self.assertEqual(tracker.errors, [])
        self.assertEqual(servo.calls, [])
        self.assertTrue(model.closed)

    def test_whole_frame_model_is_recreated_when_view_changes(self):
        class WholeFrameModel:
            name = "whole-frame"
            capabilities = frozenset()

            def __init__(self, view):
                self.view = view
                self.closed = False

            def predict(self, frame):
                return PosturePrediction("GOOD", .9, True, 1, None, None, False, self.name)

            def close(self):
                self.closed = True

        instances = []
        def factory(name, view, delegate):
            model = WholeFrameModel(view)
            instances.append(model)
            return model

        vision = LocalVisionService(self.metadata.append, camera_factory=Mock(return_value=Source()), model_factory=factory)
        self.addCleanup(vision.close)
        vision.start()
        eventually(lambda: vision.snapshot()["frames"] >= 2)
        vision.set_view("side")
        eventually(lambda: len(instances) == 2)
        self.assertTrue(instances[0].closed)
        self.assertEqual(instances[1].view, "side")
        eventually(lambda: vision.snapshot()["observation"] is not None)
        self.assertEqual(vision.snapshot()["status"], "running")

    def test_presence_uses_model_presence_while_camera_moves(self):
        class PresenceModel:
            name = "presence-model"
            capabilities = frozenset({"person_box"})

            def predict(self, frame):
                # Some models report presence without estimating a person count.
                return PosturePrediction("GOOD", .9, True, 0, (.2, .2, .7, .8), None, False, self.name)

            def close(self):
                pass

        tracker = StubTracker(TrackerOutput("SETTLING", "none", camera_moving=True))
        vision = LocalVisionService(self.metadata.append, camera_factory=Mock(return_value=Source()),
                                    model_factory=lambda name, view, delegate: PresenceModel(), tracker=tracker)
        self.addCleanup(vision.close)
        vision.start()
        eventually(lambda: len(self.native()) >= 1)
        self.assertTrue(self.native()[0]["person_detected"])
        self.assertEqual(self.native()[0]["posture"], "UNKNOWN")

    def test_laptop_profile_never_gates_posture(self):
        vision, _ = self.make(Source(lux=None))
        vision.start()
        eventually(lambda: len(self.native()) >= 3)
        vision.stop()
        for item in self.native():
            self.assertNotIn("camera_moving", item)
            self.assertNotIn("tracker_state", item)
            self.assertIsNone(item["lux_estimate"])
            self.assertEqual(item["posture"], "GOOD")

    def test_stop_releases_servo_and_resets_tracker(self):
        servo, tracker = LoggingServo(), PanTracker()
        vision, _ = self.make(Source(), [pose_at(.9)], tracker=tracker, servo=servo, profile="pi")
        vision.start()
        eventually(lambda: any(call[0] == "pulse" for call in servo.calls))
        vision.stop()
        self.assertEqual(servo.calls[-1], ("release",))
        self.assertEqual(tracker.update(None, 0.0).state, "IDLE")  # SETTLING until reset

    def test_worker_error_also_releases_servo(self):
        servo = LoggingServo()
        vision, _ = self.make(Source(failing=True), tracker=PanTracker(), servo=servo, profile="pi")
        with self.assertLogs("focusguard.vision", level="ERROR"):
            vision.start()
            eventually(lambda: vision.snapshot()["status"] == "error")
            eventually(lambda: servo.calls and servo.calls[-1] == ("release",))

    def test_ten_failed_reads_raise_disconnect(self):
        source = Source(failing=True)
        vision, _ = self.make(source)
        with self.assertLogs("focusguard.vision", level="ERROR"):
            vision.start()
            eventually(lambda: vision.snapshot()["status"] == "error")
            eventually(lambda: source.closed == 1)
        self.assertEqual(source.reads, 10)
        self.assertIn("disconnected", vision.snapshot()["error"])

    def test_disconnect_message_carries_the_last_camera_error(self):
        source = Source(failing=True, last_error="capture_request failed: pipeline stopped")
        vision, _ = self.make(source)
        with self.assertLogs("focusguard.vision", level="ERROR"):
            vision.start()
            eventually(lambda: vision.snapshot()["status"] == "error")
        self.assertIn("pipeline stopped", vision.snapshot()["error"])

    def test_nine_failed_reads_are_skipped(self):
        vision, _ = self.make(Source(misses=9))
        vision.start()
        eventually(lambda: vision.snapshot()["frames"] >= 2)
        self.assertEqual(vision.snapshot()["status"], "running")

    def test_inference_receives_rgb_frames(self):
        vision, inference = self.make(Source())
        vision.start()
        eventually(lambda: inference.frames)
        vision.stop()
        self.assertEqual(inference.frames[0].shape, (48, 64, 3))


class RuntimeWiringTests(unittest.TestCase):
    def test_default_service_receives_profile_tracker_and_servo(self):
        from backend.main import Runtime
        tracker, servo = PanTracker(), LoggingServo()
        hardware = Mock(profile="pi", tracker=tracker, servo=servo)
        runtime = Runtime(db_path=":memory:", hardware_factory=lambda: hardware)
        self.addCleanup(runtime.store.close)
        vision = runtime.vision
        self.assertEqual((vision._profile, vision._tracker, vision._servo), ("pi", tracker, servo))

    def test_custom_vision_factory_receives_only_the_callback(self):
        from backend.main import Runtime
        factory = Mock()
        runtime = Runtime(db_path=":memory:", vision_factory=factory)
        self.addCleanup(runtime.store.close)
        factory.assert_called_once_with(runtime._receive_vision_metadata)


class CameraFactoryTests(unittest.TestCase):
    def test_pi_profile_uses_the_factory_environment(self):
        env = {"CAMERA_WIDTH": "320", "CAMERA_HEIGHT": "240", "CAMERA_ROTATE": "180",
               "CAMERA_FULL_FOV": "0", "CAMERA_SENSOR_MODE": "1640x1232"}
        with patch.dict("os.environ", env), patch("backend.vision.service.PiCameraSource") as source:
            camera = service._camera_factory(0, "pi")
        source.assert_called_once_with(width=320, height=240, rotate=180, full_fov=False, sensor_mode=(1640, 1232))
        self.assertIs(camera, source.return_value)

    def test_laptop_profile_reports_an_unopenable_camera(self):
        capture = Mock()
        capture.isOpened.return_value = False
        cv2 = Mock()
        cv2.VideoCapture.return_value = capture
        with patch("backend.vision.service.importlib.import_module", return_value=cv2):
            with self.assertRaisesRegex(OSError, r"Camera 2 could not be opened\."):
                service._camera_factory(2, "laptop")
        capture.release.assert_called_once_with()

    def test_none_profile_uses_the_opencv_source(self):
        capture = Mock()
        capture.isOpened.return_value = True
        capture.read.return_value = (True, np.zeros((4, 6, 3), np.uint8))
        cv2 = Mock()
        cv2.VideoCapture.return_value = capture
        with patch("backend.vision.service.importlib.import_module", return_value=cv2):
            camera = service._camera_factory(0, "none")
        frame = camera.read()
        self.assertIsNotNone(frame)
        camera.close()
        capture.release.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
