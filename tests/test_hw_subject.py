import unittest

from backend.vision.pan_subject import choose_subject, subject_center_x, tracking_error


def lm(x, y, vis=0.9):
    return {"x": x, "y": y, "z": 0.0, "visibility": vis, "presence": 1.0}


def blank(n=33):
    return [lm(0.5, 0.5, 0.0) for _ in range(n)]


class SubjectTests(unittest.TestCase):
    def test_center_from_shoulders_and_hips(self):
        pose = blank()
        for i, x in zip((11, 12, 23, 24), (0.4, 0.6, 0.4, 0.6)):
            pose[i] = lm(x, 0.5)
        self.assertAlmostEqual(subject_center_x(pose), 0.5)
        self.assertEqual(tracking_error(0.75), 0.5)
        self.assertEqual(tracking_error(2.0), 1.0)
        self.assertEqual(tracking_error(-1.0), -1.0)

    def test_partial_visibility_and_nose_fallback(self):
        pose = blank()
        pose[12] = lm(0.9, 0.5)
        self.assertAlmostEqual(subject_center_x(pose), 0.9)
        pose = blank()
        pose[0] = lm(0.2, 0.3)
        self.assertAlmostEqual(subject_center_x(pose), 0.2)
        self.assertIsNone(subject_center_x(blank()))
        self.assertIsNone(tracking_error(None))

    def test_invalid_landmarks_ignored(self):
        pose = blank()
        pose[11] = lm(1.5, 0.5)
        pose[12] = {"x": 0.3, "y": 0.5}
        pose[23] = lm(float("nan"), 0.5)
        self.assertIsNone(subject_center_x(pose))
        self.assertAlmostEqual(subject_center_x([lm(0.4, 0.4)]), 0.4)

    def test_choose_largest_pose(self):
        small = blank()
        small[0], small[1] = lm(0.4, 0.4), lm(0.5, 0.5)
        large = blank()
        large[0], large[1] = lm(0.1, 0.1), lm(0.9, 0.9)
        self.assertEqual(choose_subject([small, large]), 1)
        self.assertEqual(choose_subject([large, small]), 0)
        self.assertIsNone(choose_subject([]))
        self.assertIsNone(choose_subject([blank()]))

    def test_choose_ties_and_single_point(self):
        one = blank()
        one[0] = lm(0.5, 0.5)
        self.assertEqual(choose_subject([blank(), one]), 1)
        self.assertEqual(choose_subject([one, one]), 0)


if __name__ == "__main__":
    unittest.main()
