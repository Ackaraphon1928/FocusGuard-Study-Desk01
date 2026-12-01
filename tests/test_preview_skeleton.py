"""The camera preview draws the research demo's OMNI-15 skeleton (live_demo.draw_omni_skeleton)."""

import importlib.util
import unittest

import numpy as np

from backend.vision.desk_geometry import OMNI_MP_INDICES
from backend.vision.preview_skeleton import draw_omni_skeleton, omni_from_landmarks

# OMNI-15 points of an upright sitter (normalized): face, shoulders, elbows, wrists, hips.
_OMNI = [(.50, .30), (.48, .28), (.52, .28), (.45, .29), (.55, .29), (.48, .34), (.52, .34),
         (.40, .45), (.60, .45), (.36, .60), (.64, .60), (.40, .72), (.60, .72), (.42, .90), (.58, .90)]


def _pose33(hip_visibility=1.0):
    pose = [{"x": 0.0, "y": 0.0, "visibility": 0.0} for _ in range(33)]
    for omni, mp in enumerate(OMNI_MP_INDICES):
        x, y = _OMNI[omni]
        pose[mp] = {"x": x, "y": y, "visibility": hip_visibility if omni in (13, 14) else 1.0}
    return pose


class PreviewSkeletonTests(unittest.TestCase):
    def test_landmarks_map_back_to_omni15(self):
        points, visibility = omni_from_landmarks(_pose33())
        self.assertEqual(points.shape, (15, 2))
        np.testing.assert_allclose(points, np.array(_OMNI, dtype=np.float32))
        self.assertTrue((visibility == 1).all())

    @unittest.skipUnless(importlib.util.find_spec("cv2"), "Optional OpenCV is not installed")
    def test_draws_the_neck_anchor_and_green_shoulders(self):
        frame = np.zeros((400, 400, 3), dtype=np.uint8)
        draw_omni_skeleton(frame, *omni_from_landmarks(_pose33()))
        # Shoulder midpoint: filled magenta anchor (BGR 255, 80, 255).
        self.assertEqual(frame[180, 200].tolist(), [255, 80, 255])
        # Left shoulder joint: green (BGR 50, 255, 120).
        self.assertEqual(frame[180, 160].tolist(), [50, 255, 120])

    @unittest.skipUnless(importlib.util.find_spec("cv2"), "Optional OpenCV is not installed")
    def test_torso_is_drawn_only_when_hips_are_clearly_visible(self):
        hidden = np.zeros((400, 400, 3), dtype=np.uint8)
        draw_omni_skeleton(hidden, *omni_from_landmarks(_pose33(hip_visibility=.5)))
        shown = np.zeros((400, 400, 3), dtype=np.uint8)
        draw_omni_skeleton(shown, *omni_from_landmarks(_pose33(hip_visibility=.9)))
        hip_line = (slice(358, 363), slice(175, 225))
        self.assertEqual(int(hidden[hip_line].sum()), 0)
        self.assertGreater(int(shown[hip_line].sum()), 0)


if __name__ == "__main__":
    unittest.main()
