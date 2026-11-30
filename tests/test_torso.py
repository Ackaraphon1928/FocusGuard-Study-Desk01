"""Silhouette confidence and ownership checks without a camera or model asset."""
import importlib.util
import unittest

import numpy as np

from backend.vision.torso import extract_torso_signals


@unittest.skipUnless(importlib.util.find_spec("cv2"), "OpenCV vision extra is unavailable")
class TorsoSignalsTests(unittest.TestCase):
    def test_visible_garment_supports_tracking_without_face_points(self):
        masks = np.zeros((6, 100, 200), dtype=np.float32)
        masks[4, 20:95, 40:160] = .9
        signals = extract_torso_signals(masks)
        self.assertIsNotNone(signals)
        self.assertAlmostEqual(signals["centerX"], .5, delta=.02)
        self.assertGreater(signals["confidence"], .7)
        self.assertIsNone(signals["skinX"])
        self.assertIsNone(signals["skinLevel"])
        self.assertEqual(signals["skinArea"], 0)

    def test_two_similarly_sized_garments_need_an_unambiguous_anchor(self):
        masks = np.zeros((6, 100, 200), dtype=np.float32)
        masks[4, 25:85, 15:70] = .9
        masks[4, 25:85, 130:185] = .9
        masks[2, :25, 146:167] = .8
        self.assertIsNone(extract_torso_signals(masks))
        self.assertIsNone(extract_torso_signals(masks, anchor=.5))
        signals = extract_torso_signals(masks, anchor=.8)
        self.assertIsNotNone(signals)
        self.assertAlmostEqual(signals["centerX"], .8, delta=.03)
        self.assertAlmostEqual(signals["skinX"], .78, delta=.02)
        self.assertAlmostEqual(signals["skinLevel"], .24, delta=.02)

    def test_small_garment_like_region_cannot_become_a_subject(self):
        masks = np.zeros((6, 100, 200), dtype=np.float32)
        masks[4, 20:40, 80:120] = .99
        self.assertIsNone(extract_torso_signals(masks, anchor=.5))
