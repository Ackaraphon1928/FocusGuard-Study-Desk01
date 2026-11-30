"""The posture model boundary accepts alternate models without inventing data."""

import math
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from backend.config import posture_model_name
from backend.vision.contract import PosturePrediction, validate_model_capabilities, validate_prediction
from backend.vision.pan_subject import prediction_center_x


class PredictionContractTests(unittest.TestCase):
    def model(self, *capabilities):
        return SimpleNamespace(name="fake", capabilities=frozenset(capabilities))

    def prediction(self, **changes):
        values = dict(label="GOOD", confidence=0.9, person_detected=True, person_count=1,
                      person_box=None, keypoints=None, calibrating=False, model="fake")
        values.update(changes)
        return PosturePrediction(**values)

    def test_accepts_minimum_prediction(self):
        prediction = self.prediction()
        self.assertIs(validate_prediction(prediction, self.model()), prediction)

    def test_accepts_numpy_numeric_scalars_and_rejects_boolean_counts(self):
        prediction = self.prediction(confidence=np.float32(.9), person_count=np.int64(1),
                                     keypoints={"nose": (np.float32(.5), np.float32(.4))})
        self.assertIs(validate_prediction(prediction, self.model("keypoints")), prediction)
        with self.assertRaises(ValueError):
            validate_prediction(self.prediction(person_count=True), self.model())

    def test_empty_model_name_uses_default(self):
        for value in ("", "   "):
            with self.subTest(value=value), patch.dict("os.environ", {"POSTURE_MODEL": value}):
                self.assertEqual(posture_model_name(), "desk_camera")

    def test_rejects_unknown_label(self):
        with self.assertRaises(ValueError):
            validate_prediction(self.prediction(label="BAD"), self.model())

    def test_rejects_undeclared_box_and_keypoints(self):
        with self.assertRaises(ValueError):
            validate_prediction(self.prediction(person_box=(0.1, 0.2, 0.8, 0.9)), self.model())
        with self.assertRaises(ValueError):
            validate_prediction(self.prediction(keypoints={"nose": (0.5, 0.5)}), self.model())

    def test_rejects_nonfinite_or_out_of_range_confidence(self):
        for confidence in (-0.1, 1.1, math.nan, math.inf):
            with self.subTest(confidence=confidence), self.assertRaises(ValueError):
                validate_prediction(self.prediction(confidence=confidence), self.model())

    def test_does_not_guess_label_from_low_confidence(self):
        prediction = self.prediction(confidence=0.1)
        self.assertEqual(validate_prediction(prediction, self.model()).label, "GOOD")

    def test_declared_geometry_is_normalized_and_validated(self):
        model = self.model("person_box", "keypoints")
        prediction = self.prediction(person_box=(0.0, 0.1, 1.0, 0.9), keypoints={"nose": (0.5, 0.0)})
        self.assertIs(validate_prediction(prediction, model), prediction)
        for box in ((0.8, 0.2, 0.3, 0.9), (0.0, 0.1, 1.1, 0.9)):
            with self.subTest(box=box), self.assertRaises(ValueError):
                validate_prediction(self.prediction(person_box=box), model)
        with self.assertRaises(ValueError):
            validate_prediction(self.prediction(keypoints={"nose": (0.5, math.nan)}), model)

    def test_calibration_requires_capability(self):
        with self.assertRaises(ValueError):
            validate_prediction(self.prediction(calibrating=True), self.model())
        prediction = self.prediction(calibrating=True)
        self.assertIs(validate_prediction(prediction, self.model("calibration")), prediction)

    def test_frame_capabilities_accept_a_model_with_the_declared_hooks(self):
        model = self.model("camera_configuration", "frame_observation", "motion_suspension")
        model.configure_camera = lambda **_: None
        model.observe = lambda *_: self.prediction()
        model.predict_still = lambda *_: self.prediction()
        model.suspend = lambda: None
        validate_model_capabilities(model)
        for method in ("configure_camera", "observe", "predict_still", "suspend"):
            original = getattr(model, method)
            setattr(model, method, None)
            with self.subTest(method=method), self.assertRaisesRegex(ValueError, method):
                validate_model_capabilities(model)
            setattr(model, method, original)

    def test_motion_suspension_requires_two_phase_observation(self):
        model = self.model("motion_suspension")
        model.suspend = lambda: None
        with self.assertRaisesRegex(ValueError, "requires frame_observation"):
            validate_model_capabilities(model)

    def test_tracking_uses_box_before_shoulders(self):
        prediction = self.prediction(person_box=(0.2, 0.0, 0.6, 1.0),
                                     keypoints={"left_shoulder": (0.7, 0.4), "right_shoulder": (0.9, 0.4)})
        self.assertAlmostEqual(prediction_center_x(prediction), 0.4)

    def test_tracking_uses_both_shoulders_when_no_box_is_available(self):
        prediction = self.prediction(keypoints={"left_shoulder": (0.3, 0.4), "right_shoulder": (0.5, 0.4)})
        self.assertAlmostEqual(prediction_center_x(prediction), 0.4)
        self.assertIsNone(prediction_center_x(self.prediction(keypoints={"left_shoulder": (0.3, 0.4)})))
        self.assertIsNone(prediction_center_x(self.prediction()))

    def test_tracking_never_follows_geometry_without_person_presence(self):
        prediction = self.prediction(person_detected=False, person_count=0, person_box=(0.2, 0.0, 0.6, 1.0))
        self.assertIsNone(prediction_center_x(prediction))
