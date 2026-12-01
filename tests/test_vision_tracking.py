"""The local vision worker reads FrameSource frames and drives the pan tracker; no real device is opened."""
from __future__ import annotations

from pathlib import Path
import json
from tempfile import TemporaryDirectory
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
from backend.vision.contract import LocalPostureDetails, PosturePrediction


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

    def test_invalid_prediction_is_dropped_and_next_frame_is_processed(self):
        class Model:
            name = "fake"
            capabilities = frozenset({"keypoints"})
            def __init__(self):
                self.calls = 0
            def predict(self, frame):
                self.calls += 1
                point = 1 if self.calls == 1 else (np.float32(.5), np.float32(.5))
                return PosturePrediction("GOOD", np.float32(.9), True, np.int64(1), None, {"nose": point}, False, self.name)
            def close(self):
                pass
        model = Model()
        vision = LocalVisionService(self.metadata.append, camera_factory=Mock(return_value=Source()), model_factory=lambda *args: model)
        self.addCleanup(vision.close)
        with self.assertLogs("focusguard.vision", level="WARNING"):
            vision.start()
            eventually(lambda: vision.snapshot()["frames"] >= 1)
        self.assertGreaterEqual(model.calls, 2)
        self.assertEqual(vision.snapshot()["status"], "running")
        json.dumps(vision.snapshot())

    def test_injected_model_restores_and_saves_calibration(self):
        class Model:
            name = "fake"
            capabilities = frozenset({"calibration"})
            def __init__(self):
                self.payload = None
                self.status = "needed"
            def load_calibration(self, payload):
                self.payload = payload
                self.status = "ready"
            def export_calibration(self):
                return self.payload
            def start_calibration(self):
                self.payload = {"baseline": "new"}
                self.status = "ready"
            def calibration_status(self):
                return {"status": self.status, "frames": 0, "required": 0}
            def predict(self, frame):
                return PosturePrediction("GOOD", .9, True, 1, None, None, False, self.name)
            def close(self):
                pass
        with TemporaryDirectory() as directory:
            path = Path(directory) / "calibration.json"
            path.write_text('{"baseline": "old"}')
            model = Model()
            vision = LocalVisionService(self.metadata.append, camera_factory=Mock(return_value=Source()), model_factory=lambda *args: model)
            self.addCleanup(vision.close)
            with patch.dict("os.environ", {"CALIBRATION_FILE": str(path)}):
                vision.start()
                eventually(lambda: vision.snapshot()["frames"] >= 1)
                self.assertEqual(model.payload, {"baseline": "old"})
                self.assertEqual(vision.capture_state()["calibration"], model.payload)
                vision.calibrate()
                eventually(lambda: json.loads(path.read_text()) == {"baseline": "new"})
                self.assertEqual(vision.capture_state()["calibration"], {"baseline": "new"})
                vision.stop()
                model.payload, model.status = None, "needed"
                vision.start(calibration={"baseline": "handoff"}, restore_persisted=False)
                eventually(lambda: vision.snapshot()["frames"] >= 1)
                self.assertEqual(model.payload, {"baseline": "handoff"})
                vision.stop()

    def test_failed_view_rebuild_keeps_old_model_and_restores_view(self):
        class Model:
            name = "fake"
            capabilities = frozenset()
            def predict(self, frame):
                return PosturePrediction("GOOD", .9, True, 1, None, None, False, self.name)
            def close(self):
                pass
        model = Model()
        def factory(name, view, delegate):
            if view == "side":
                raise ValueError("cannot build")
            return model
        vision = LocalVisionService(self.metadata.append, camera_factory=Mock(return_value=Source()), model_factory=factory)
        self.addCleanup(vision.close)
        vision.start()
        eventually(lambda: vision.snapshot()["frames"] >= 1)
        with self.assertLogs("focusguard.vision", level="ERROR"):
            vision.set_view("side")
            eventually(lambda: vision.snapshot()["view"] == "front")
        self.assertEqual(vision.snapshot()["status"], "running")

    def test_failed_old_close_does_not_close_replacement_or_retry_old(self):
        class Model:
            name = "fake"
            capabilities = frozenset()
            def __init__(self, fail):
                self.fail, self.closes = fail, 0
            def predict(self, frame):
                return PosturePrediction("GOOD", .9, True, 1, None, None, False, self.name)
            def close(self):
                self.closes += 1
                if self.fail:
                    raise RuntimeError("close failed")
        models = []
        def factory(name, view, delegate):
            model = Model(view == "front")
            models.append(model)
            return model
        vision = LocalVisionService(self.metadata.append, camera_factory=Mock(return_value=Source()), model_factory=factory)
        self.addCleanup(vision.close)
        vision.start()
        eventually(lambda: vision.snapshot()["frames"] >= 1)
        with self.assertLogs("focusguard.vision", level="ERROR"):
            vision.set_view("side")
            eventually(lambda: models[0].closes == 1)
        eventually(lambda: vision.snapshot()["observation"] is not None)
        vision.stop()
        self.assertEqual([model.closes for model in models], [1, 1])

    def test_injected_model_gpu_failure_retries_on_cpu(self):
        class Model:
            name = "fake"
            capabilities = frozenset()
            def predict(self, frame):
                return PosturePrediction("GOOD", .9, True, 1, None, None, False, self.name)
            def close(self):
                pass
        delegates = []
        def factory(name, view, delegate):
            delegates.append(delegate)
            if delegate == "GPU":
                raise RuntimeError("no GPU")
            return Model()
        vision = LocalVisionService(self.metadata.append, camera_factory=Mock(return_value=Source()), model_factory=factory)
        self.addCleanup(vision.close)
        with patch.dict("os.environ", {"VISION_DELEGATE": "gpu"}), self.assertLogs("focusguard.vision", level="WARNING"):
            vision.start()
            eventually(lambda: vision.snapshot()["frames"] >= 1)
        self.assertEqual(delegates, ["GPU", "CPU"])
        self.assertEqual(vision.snapshot()["delegate"], "CPU")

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

class AdaptedDeskTrackingTests(unittest.TestCase):
    def test_pulse_frame_skips_classification_and_calibration(self):
        from backend.vision.desk_camera import DeskPostureModel

        engine = Mock()
        engine.calibration_progress = ("collecting", 0, 18)
        model = DeskPostureModel("front", engine=engine)
        points = np.zeros((15, 2), dtype=np.float32)
        points[0], points[7], points[8] = (.82, .35), (.72, .58), (.92, .58)
        pose = Mock(points=points, visibility=np.ones(15))

        def detect(_frame, _timestamp):
            return engine.landmarker.select([pose])

        engine.landmarker.detect.side_effect = detect
        servo = Mock(busy_until=0.0)
        vision = LocalVisionService(lambda _: None, camera_factory=lambda *_: Source(),
                                    model_factory=lambda *_: model, tracker=PanTracker(), servo=servo)
        self.addCleanup(vision.close)
        with patch.dict("os.environ", {"VISION_DELEGATE": "cpu", "CALIBRATION_FILE": ""}):
            vision.start()
            eventually(lambda: vision.snapshot()["observation"] is not None)
            self.assertEqual(vision.snapshot()["observation"]["result"]["posture"], "UNKNOWN")
            self.assertTrue(vision.snapshot()["cameraMoving"])
            vision.stop()
        self.assertGreater(servo.pulse.call_args.args[0], 0)
        engine.predict_pose.assert_not_called()
        servo.release.assert_called()

    def test_a_single_unreliable_frame_keeps_the_calibration_samples(self):
        from backend.vision.desk_camera import DeskPostureModel

        engine = Mock()
        engine.calibration_progress = ("collecting", 9, 18)
        model = DeskPostureModel("front", engine=engine)
        model._pose = Mock(visibility=np.array([.0] * 7 + [.2, .2] + [.0] * 6))  # pyright: ignore[reportPrivateUsage]
        observation = PosturePrediction("UNKNOWN", 0.0, True, 1, None, None, True, "desk_camera")
        model.predict_still(np.zeros((4, 4, 3), np.uint8), observation, 0)
        engine.reset_calibration.assert_not_called()  # only camera motion restarts the collection
        engine.reset_temporal.assert_called()  # but the temporal evidence is dropped
        model.suspend()
        engine.reset_calibration.assert_called_once()

    def test_a_calibration_saved_by_the_old_model_is_rejected_not_loaded(self):
        from backend.vision.desk_camera import DeskPostureModel

        engine = Mock()
        engine.calibration_progress = ("needed", 0, 18)
        model = DeskPostureModel("front", engine=engine)
        for payload in ({"schema": "focusguard.calibration.v1", "view": "front", "baseline": {}}, {}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                model.load_calibration(payload)
        engine.clear_calibration.assert_not_called()

    def test_competing_subjects_yield_no_tracking_center(self):
        from backend.vision.desk_camera import DeskPostureModel
        from backend.vision.pan_subject import prediction_center_x

        engine = Mock()
        engine.calibration_progress = ("needed", 0, 18)
        model = DeskPostureModel("front", engine=engine)

        def person(x):
            points = np.zeros((15, 2), dtype=np.float32)
            points[0], points[7], points[8] = (x, .34), (x - .11, .58), (x + .11, .58)
            return Mock(points=points, visibility=np.ones(15))

        def detect(_frame, _timestamp):
            return engine.landmarker.select([person(.27), person(.72)])

        engine.landmarker.detect.side_effect = detect
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        pred = model.predict(frame)
        self.assertEqual((pred.label, pred.person_count), ("UNKNOWN", 2))
        self.assertTrue(model.subject["ambiguous"])
        self.assertIsNone(prediction_center_x(pred))
        engine.predict_pose.assert_not_called()

class ModelCapabilityTrackingTests(unittest.TestCase):
    def test_observer_path_honours_the_photo_hand_in_pan_hold(self):
        from backend.vision.tracker import TrackerConfig

        model = Mock(name="alternate", capabilities=frozenset({
            "camera_configuration", "frame_observation", "motion_suspension", "keypoints",
        }))
        model.name = "alternate"
        model.observe.return_value = PosturePrediction(
            "UNKNOWN", 0.0, True, 1, None, {"torso_center": (.8, .6)}, False, model.name,
        )
        model.predict_still.return_value = PosturePrediction("GOOD", .9, True, 1, None, None, False, model.name)
        tracker = StubTracker(TrackerOutput("TRACKING", "pulse", .08, .045, False))
        tracker.config = TrackerConfig()
        servo = Mock(busy_until=0.0)
        vision = LocalVisionService(lambda _: None, camera_factory=lambda *_: Source(),
                                    model_factory=lambda *_: model, tracker=tracker, servo=servo,
                                    keep_desk=True)
        self.addCleanup(vision.close)
        with patch.dict("os.environ", {"VISION_DELEGATE": "cpu", "CALIBRATION_FILE": ""}):
            vision.start()
            eventually(lambda: len(tracker.errors) > 0)
            vision.hold_pan()
            servo.brake.assert_called()
            updates, pulses = len(tracker.errors), servo.pulse.call_count
            self.assertIsNone(vision.held_pan_frame())  # no settled frame captured after the hold yet
            eventually(lambda: vision.held_pan_frame() is not None, timeout=5)  # a fresh frame, camera still
            frames = model.observe.call_count
            eventually(lambda: model.observe.call_count > frames + 3)
            self.assertEqual(len(tracker.errors), updates)  # the tracker was never asked again
            self.assertEqual(servo.pulse.call_count, pulses)  # and the servo never pulsed
            vision.release_pan()
            eventually(lambda: len(tracker.errors) > updates)  # tracking resumes after the release
            vision.stop()

    def _pan_calibration_model(self, status):
        """A desk-style model whose upright baseline is cleared by `invalidate_pan_calibration`."""
        ready = {"status": "ready", "frames": 18, "required": 18}
        needed = {"status": "needed", "frames": 0, "required": 18}
        model = Mock(capabilities=frozenset({
            "calibration", "frame_observation", "motion_suspension", "keypoints", "pan_invalidates_calibration",
        }))
        model.name = "desk_camera"
        model.observe.return_value = PosturePrediction(
            "UNKNOWN", 0.0, True, 1, None, {"torso_center": (.8, .6)}, False, model.name,
        )
        model.predict_still.return_value = PosturePrediction("GOOD", .9, True, 1, None, None, False, model.name)
        model.calibration_status.return_value = ready if status == "ready" else needed
        model.export_calibration.return_value = {"baseline": 1}

        def invalidate():
            model.calibration_status.return_value = needed

        model.invalidate_pan_calibration.side_effect = invalidate
        return model, ready

    def _pan_calibration_vision(self, model, pulse):
        """A worker whose tracker stays centred until the test releases a pulse; `pulse` is the servo's side effect."""
        from backend.vision.tracker import TrackerConfig

        tracker = StubTracker(TrackerOutput("CENTERED", "none"))
        tracker.config = TrackerConfig()
        servo = Mock(busy_until=0.0)

        def pulse_and_centre(speed, seconds):
            tracker.output = TrackerOutput("CENTERED", "none")
            pulse(speed, seconds)

        servo.pulse.side_effect = pulse_and_centre
        vision = LocalVisionService(lambda _: None, camera_factory=lambda *_: Source(),
                                    model_factory=lambda *_: model, tracker=tracker, servo=servo)
        return vision, tracker

    def test_pulse_retires_the_saved_calibration_right_after_moving_the_servo(self):
        model, ready = self._pan_calibration_model("ready")
        file_existed_at_pulse = []
        paths = []
        vision, tracker = self._pan_calibration_vision(
            model, lambda _speed, _seconds: file_existed_at_pulse.append(paths[0].exists()))

        with TemporaryDirectory() as temporary:
            filename = Path(temporary) / "calibration.json"
            paths.append(filename)
            filename.write_text('{"baseline": 1}', encoding="utf-8")
            with patch.dict("os.environ", {"VISION_DELEGATE": "cpu", "CALIBRATION_FILE": str(filename)}):
                vision.start()
                try:
                    eventually(lambda: vision.snapshot()["observation"] is not None)
                    self.assertTrue(filename.is_file())
                    self.assertEqual(vision.capture_state()["calibration"], {"baseline": 1})
                    tracker.output = TrackerOutput("TRACKING", "pulse", .08, .045, True)
                    eventually(lambda: bool(file_existed_at_pulse))
                    eventually(lambda: not filename.exists())
                    self.assertEqual(file_existed_at_pulse, [True])  # retired after the pulse, not before
                    self.assertIsNone(vision.capture_state()["calibration"])
                    eventually(lambda: not vision.snapshot()["cameraMoving"])
                    model.export_calibration.return_value = {"baseline": 2}
                    model.calibration_status.return_value = ready
                    eventually(filename.is_file)
                    self.assertEqual(json.loads(filename.read_text(encoding="utf-8")), {"baseline": 2})
                finally:
                    vision.stop()

    def test_failing_calibration_file_removal_does_not_stop_the_worker_or_the_pulse(self):
        model, _ = self._pan_calibration_model("ready")
        pulses = []
        vision, tracker = self._pan_calibration_vision(model, lambda _speed, _seconds: pulses.append(1))

        with TemporaryDirectory() as temporary:
            filename = Path(temporary) / "calibration.json"
            filename.write_text('{"baseline": 1}', encoding="utf-8")
            with patch.dict("os.environ", {"VISION_DELEGATE": "cpu", "CALIBRATION_FILE": str(filename)}), \
                    patch.object(Path, "unlink", side_effect=PermissionError("read-only")):
                vision.start()
                try:
                    eventually(lambda: vision.snapshot()["observation"] is not None)
                    tracker.output = TrackerOutput("TRACKING", "pulse", .08, .045, True)
                    eventually(lambda: bool(pulses))
                    eventually(lambda: model.invalidate_pan_calibration.called)
                    self.assertIsNone(vision.capture_state()["calibration"])
                    frames = vision.snapshot()["frames"]
                    eventually(lambda: vision.snapshot()["frames"] > frames)  # the worker keeps running
                    self.assertEqual(vision.snapshot()["status"], "running")
                finally:
                    vision.stop()

    def test_failing_servo_pulse_keeps_the_calibration_and_its_file(self):
        model, _ = self._pan_calibration_model("ready")
        attempts = []

        def failing_pulse(_speed, _seconds):
            attempts.append(1)
            raise OSError("pwm write failed")

        vision, tracker = self._pan_calibration_vision(model, failing_pulse)
        with TemporaryDirectory() as temporary:
            filename = Path(temporary) / "calibration.json"
            filename.write_text('{"baseline": 1}', encoding="utf-8")
            with patch.dict("os.environ", {"VISION_DELEGATE": "cpu", "CALIBRATION_FILE": str(filename)}):
                vision.start()
                try:
                    eventually(lambda: vision.snapshot()["observation"] is not None)
                    tracker.output = TrackerOutput("TRACKING", "pulse", .08, .045, True)
                    eventually(lambda: bool(attempts))
                    frames = vision.snapshot()["frames"]
                    eventually(lambda: vision.snapshot()["frames"] > frames + 2)
                    model.invalidate_pan_calibration.assert_not_called()
                    self.assertTrue(filename.is_file())
                    self.assertEqual(vision.capture_state()["calibration"], {"baseline": 1})
                finally:
                    vision.stop()

    def test_pulse_without_a_calibration_does_no_filesystem_work(self):
        model, _ = self._pan_calibration_model("needed")
        pulses = []
        vision, tracker = self._pan_calibration_vision(model, lambda _speed, _seconds: pulses.append(1))

        with TemporaryDirectory() as temporary:
            filename = Path(temporary) / "calibration.json"
            with patch.dict("os.environ", {"VISION_DELEGATE": "cpu", "CALIBRATION_FILE": str(filename)}), \
                    patch.object(Path, "unlink") as unlink:
                vision.start()
                try:
                    eventually(lambda: vision.snapshot()["observation"] is not None)
                    tracker.output = TrackerOutput("TRACKING", "pulse", .08, .045, True)
                    eventually(lambda: bool(pulses))
                    eventually(lambda: not vision.snapshot()["cameraMoving"])
                    unlink.assert_not_called()
                    model.invalidate_pan_calibration.assert_not_called()
                finally:
                    vision.stop()

    def test_pan_invalidation_cannot_be_combined_with_frame_context(self):
        from backend.vision.contract import validate_model_capabilities

        def model(*capabilities):
            instance = Mock(capabilities=frozenset(capabilities))
            instance.name = "stub"
            return instance

        base = ("calibration", "motion_suspension", "frame_observation", "pan_invalidates_calibration")
        validate_model_capabilities(model(*base))
        with self.assertRaisesRegex(ValueError, "frame_context"):
            validate_model_capabilities(model(*base, "frame_context"))

    def test_alternate_model_uses_configuration_observation_and_motion_hooks(self):
        from backend.vision.tracker import TrackerConfig

        model = Mock(name="alternate", capabilities=frozenset({
            "camera_configuration", "frame_observation", "motion_suspension", "keypoints", "local_details",
        }))
        model.name = "alternate"
        model.local_posture_details.return_value = LocalPostureDetails(
            {"index": 0, "ambiguous": False, "detected": 1, "reason": "single_person"}, "GOOD", True, 2 / 3,
        )
        model.observe.return_value = PosturePrediction(
            "UNKNOWN", 0.0, True, 1, None, {"torso_center": (.8, .6)}, False, model.name,
        )
        tracker = StubTracker(TrackerOutput("TRACKING", "pulse", .08, .045, True))
        tracker.config = TrackerConfig()
        servo = Mock(busy_until=0.0)
        vision = LocalVisionService(lambda _: None, camera_factory=lambda *_: Source(),
                                    model_factory=lambda *_: model, tracker=tracker, servo=servo,
                                    keep_desk=True)
        self.addCleanup(vision.close)
        with patch.dict("os.environ", {"VISION_DELEGATE": "cpu", "CALIBRATION_FILE": ""}):
            vision.start()
            eventually(lambda: vision.snapshot()["cameraMoving"])
            self.assertIsNone(vision.latest_desk())
            model.suspend.assert_called()
            model.predict_still.assert_not_called()
            model.predict_still.return_value = PosturePrediction(
                "GOOD", .9, True, 1, None, None, False, model.name,
            )
            tracker.output = TrackerOutput("CENTERED", "none")
            eventually(lambda: vision.latest_desk() is not None)
            desk = vision.latest_desk()
            assert desk is not None
            self.assertEqual(desk.prediction.label, "GOOD")
            self.assertEqual(desk.phone_in_hand_agreement, 2 / 3)
            vision.stop()
        model.configure_camera.assert_called_once()
        self.assertTrue(model.configure_camera.call_args.kwargs["pan"])
        self.assertIsInstance(model.observe.call_args.args[1], int)
        model.predict.assert_not_called()
