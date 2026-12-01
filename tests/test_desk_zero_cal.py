"""The desk model classifies before calibration, like the research live demo (zero-cal)."""

from types import SimpleNamespace
import unittest

import numpy as np

from backend.vision.desk_camera import DeskPostureModel


class _Landmarker:
    def __init__(self, pose):
        self.pose = pose
        self.select = None

    def detect(self, frame, timestamp_ms):
        return self.pose


class _Engine:
    """Answers GOOD at 0.9 with no calibration, as the research engine does in zero-cal."""

    def __init__(self, pose):
        self.landmarker = _Landmarker(pose)
        self.calibration = None
        self.calibration_frames = 18
        self.fixed_camera = True
        self.collecting = False

    @property
    def calibration_progress(self):
        return ("collecting" if self.collecting else "needed"), 0, self.calibration_frames

    def predict_pose(self, frame, pose):
        return SimpleNamespace(posture="GOOD", label="GOOD", probs={"GOOD": .9, "SLOUCH": .1},
                               phone_in_hand_agreement=None)

    def reset_calibration(self):
        self.collecting = True

    def clear_calibration(self):
        self.collecting = False

    def reset_temporal(self):
        pass

    def close(self):
        pass


def _pose():
    visibility = np.ones(15, dtype=np.float32)
    points = np.full((15, 2), .5, dtype=np.float32)
    return SimpleNamespace(points=points, visibility=visibility, world=np.zeros((15, 3), dtype=np.float32))


class DeskZeroCalTests(unittest.TestCase):
    def _run(self, model, frames=20):
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        prediction = None
        for index in range(frames):
            timestamp = 1_000 + index * 100
            prediction = model.predict_still(frame, model.observe(frame, timestamp), timestamp)
        return prediction

    def test_uncalibrated_model_reports_the_zero_cal_posture(self):
        model = DeskPostureModel("front", engine=_Engine(_pose()))
        prediction = self._run(model)
        self.assertEqual((prediction.label, prediction.confidence), ("GOOD", .9))

    def test_posture_keeps_flowing_while_calibration_collects(self):
        model = DeskPostureModel("front", engine=_Engine(_pose()))
        model.start_calibration()
        prediction = self._run(model)
        self.assertEqual(prediction.label, "GOOD")
        self.assertTrue(prediction.calibrating)


if __name__ == "__main__":
    unittest.main()
