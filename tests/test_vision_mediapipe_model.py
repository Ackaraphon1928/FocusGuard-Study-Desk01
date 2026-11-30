"""The model adapter preserves the existing classifier's results."""

import json
from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np

from backend.vision.mediapipe_model import MediaPipePostureModel
from backend.vision.posture import PostureClassifier
from backend.vision.models_registry import build_posture_model
from backend.vision.pan_subject import prediction_center_x, subject_center_x


class Inference:
    def __init__(self, poses, worlds=None):
        self.poses = poses
        self.worlds = worlds or []
        self.closed = False
        self.input = None

    def detect(self, rgb, timestamp_ms):
        self.input = rgb
        return {"landmarks": self.poses, "worldLandmarks": self.worlds}

    def close(self):
        self.closed = True


class MediaPipeModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = Path(__file__).resolve().parents[1] / "evaluation/fixtures/pc-dataset.landmarks.json"
        cls.good = next(image for image in json.loads(fixture.read_text())["images"] if image["filename"] == "GOOD.png")

    def test_same_label_and_confidence_as_existing_classifier(self):
        good = self.good
        inference = Inference(good["landmarks"], good["worldLandmarks"])
        model = MediaPipePostureModel(view="front", inference=inference)
        classifier = PostureClassifier(view="front")
        frame = np.zeros((good["height"], good["width"], 3), dtype=np.uint8)
        frame[..., 0] = 42  # BGR blue must reach the RGB detector as its blue channel.
        model.start_calibration()
        classifier.start_calibration()
        for index in range(35):
            timestamp = (index + 1) * 67
            model.set_frame_context(timestamp_ms=timestamp)
            prediction = model.predict(frame)
            expected = classifier.update({**good, "timestampMs": timestamp})
            self.assertEqual((prediction.label, prediction.confidence), (expected["posture"], expected["confidence"]))
        self.assertEqual(inference.input[0, 0].tolist(), [0, 0, 42])
        model.close()
        self.assertTrue(inference.closed)

    def test_no_person_and_multiple_people(self):
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        inference = Inference([])
        model = MediaPipePostureModel(view="front", inference=inference)
        prediction = model.predict(frame)
        self.assertEqual((prediction.label, prediction.person_detected, prediction.person_count), ("NO_PERSON", False, 0))
        inference.poses = [self.good["landmarks"][0], self.good["landmarks"][0]]
        self.assertEqual(model.predict(frame).person_count, 2)
        model.close()

    def test_tracking_matches_legacy_torso_center_despite_arm_movement(self):
        pose = deepcopy(self.good["landmarks"][0])
        for index in (16, 18, 20, 22):
            pose[index]["x"] = .95
        model = MediaPipePostureModel(view="front", inference=Inference([pose]))
        prediction = model.predict(np.zeros((480, 640, 3), dtype=np.uint8))
        self.assertAlmostEqual(prediction_center_x(prediction), subject_center_x(pose))
        model.close()

    def test_tracking_falls_back_to_nose_without_torso(self):
        pose = deepcopy(self.good["landmarks"][0])
        for index in (11, 12, 23, 24):
            pose[index]["visibility"] = 0
        model = MediaPipePostureModel(view="front", inference=Inference([pose]))
        prediction = model.predict(np.zeros((480, 640, 3), dtype=np.uint8))
        self.assertAlmostEqual(prediction_center_x(prediction), subject_center_x(pose))
        model.close()

    def test_moving_camera_does_not_advance_classifier(self):
        inference = Inference(self.good["landmarks"], self.good["worldLandmarks"])
        model = MediaPipePostureModel(view="front", inference=inference)
        model.start_calibration()
        model.set_frame_context(timestamp_ms=100, camera_moving=True)
        prediction = model.predict(np.zeros((480, 640, 3), dtype=np.uint8))
        self.assertEqual(prediction.label, "UNKNOWN")
        self.assertEqual(model.calibration_status()["frames"], 0)
        model.close()

    def test_registry_rejects_unknown_model_without_opening_assets(self):
        with patch("backend.vision.models_registry.ensure_model") as ensure:
            with self.assertRaisesRegex(ValueError, "unknown posture model"):
                build_posture_model("missing", view="front", delegate="CPU")
            ensure.assert_not_called()

    def test_registry_constructs_default_model_with_injected_inference(self):
        inference = Inference([])
        with patch("backend.vision.models_registry.ensure_model", return_value=Path("verified.task")), \
                patch("backend.vision.models_registry.MediaPipeInference", return_value=inference) as factory:
            model = build_posture_model("mediapipe", view="front", delegate="CPU")
            self.assertEqual(model.name, "mediapipe")
            factory.assert_called_once_with(Path("verified.task"), "CPU")
            model.close()
            self.assertTrue(inference.closed)
