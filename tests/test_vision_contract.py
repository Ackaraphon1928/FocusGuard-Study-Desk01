"""The posture model boundary accepts alternate models without inventing data."""

import math
import unittest
from types import SimpleNamespace

from backend.vision.contract import PosturePrediction, validate_prediction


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
