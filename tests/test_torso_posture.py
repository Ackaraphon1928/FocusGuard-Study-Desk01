"""Cropped front-camera labels share calibration and settling with pose labels."""

import unittest

from backend.vision.posture import PostureClassifier


NEUTRAL = {"centerX": .5, "span": .6, "area": .4, "skinX": None, "skinLevel": None,
           "skinArea": 0., "hairArea": 0., "personSpan": .6, "confidence": .8}


def frame(timestamp, torso=NEUTRAL, phone=None):
    return {"width": 640, "height": 170, "timestampMs": timestamp, "landmarks": [],
            "torso": torso, "phoneConfidence": phone}


class TorsoPostureTests(unittest.TestCase):
    def test_cropped_upright_calibration_round_trips_and_settles(self):
        classifier = PostureClassifier()
        result = classifier.update(frame(0))
        self.assertEqual(result["reason"], "torso_calibration_needed")
        self.assertEqual(result["geometry"]["trackingMode"], "torso_only")
        self.assertIsNone(result["geometry"]["headHeightRatio"])
        classifier.start_calibration()
        for index in range(30):
            result = classifier.update(frame(index * 100))
        self.assertEqual(result["calibration"]["status"], "ready")

        restored = PostureClassifier()
        restored.load_calibration(classifier.export_calibration())
        for index in range(7):
            result = restored.update(frame(index * 100, {**NEUTRAL, "span": .45, "area": .32}))
        self.assertEqual((result["posture"], result["personDetected"]), ("SLOUCH", True))
        result = restored.update(frame(700, None))
        self.assertEqual((result["posture"], result["personDetected"]), ("NO_PERSON", False))

    def test_phone_requires_visible_person_and_temporal_evidence(self):
        classifier = PostureClassifier()
        self.assertEqual(classifier.update(frame(0, None, .51))["posture"], "NO_PERSON")
        self.assertEqual(classifier.update(frame(100, NEUTRAL, .51))["posture"], "UNKNOWN")
        for timestamp in range(200, 800, 100):
            result = classifier.update(frame(timestamp, NEUTRAL, .51))
        self.assertEqual((result["posture"], result["reason"], result["confidence"]), ("PHONE", "tracking_phone", .51))
        self.assertEqual(classifier.update(frame(800))["posture"], "UNKNOWN")
