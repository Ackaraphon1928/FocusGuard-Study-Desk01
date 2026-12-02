"""The desk camera engine with its detectors mocked; needs neither OpenCV nor onnxruntime."""
from __future__ import annotations

import importlib
import sys
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch

import numpy as np

from backend.vision.desk_phone import PhoneEvidenceConfig

_MODULE = "backend.vision.desk_runtime"


@contextmanager
def desk_runtime_module() -> Iterator[ModuleType]:
    """``desk_runtime`` imported against a fake ``cv2``, with neither leaking out of the block.

    ``desk_runtime`` binds ``cv2`` when it is imported. Restoring ``sys.modules`` alone would leave
    the module (holding the fake) reachable as an attribute of ``backend.vision``, so it is removed
    from both.
    """
    package = importlib.import_module("backend.vision")
    with patch.dict(sys.modules, {"cv2": Mock()}):
        sys.modules.pop(_MODULE, None)
        try:
            yield importlib.import_module(_MODULE)
        finally:
            sys.modules.pop(_MODULE, None)
            if hasattr(package, "desk_runtime"):
                delattr(package, "desk_runtime")


def pose_of(desk_runtime: ModuleType) -> object:
    points = np.zeros((15, 2), np.float32)
    points[0], points[7], points[8], points[11], points[12] = (
        (.5, .25), (.35, .5), (.65, .5), (.1, .8), (.9, .8),
    )
    return desk_runtime.DeskPose(points, np.ones(15), np.zeros((15, 3)))


class ScopedImportTests(unittest.TestCase):
    def test_the_fake_cv2_and_the_module_do_not_leak(self) -> None:
        real_cv2 = sys.modules.get("cv2")
        with desk_runtime_module() as desk_runtime:
            self.assertIs(sys.modules[_MODULE], desk_runtime)
            self.assertIsInstance(desk_runtime.cv2, Mock)
        self.assertNotIn(_MODULE, sys.modules)
        self.assertIs(sys.modules.get("cv2"), real_cv2)
        self.assertFalse(hasattr(sys.modules["backend.vision"], "desk_runtime"))


class PhoneDetectorTests(unittest.TestCase):
    def test_phone_evidence_requires_a_nearby_wrist(self) -> None:
        frame = np.zeros((48, 48, 3), np.uint8)
        with desk_runtime_module() as desk_runtime:
            pose = pose_of(desk_runtime)
            detector = desk_runtime.PhoneDetector.__new__(desk_runtime.PhoneDetector)
            boxes = np.array([[.45, .52, .5, .62]])
            with patch.object(detector, "candidate_boxes", return_value=(boxes, np.array([.9]))):
                self.assertGreater(detector.scores(frame, pose)[0], .09)
                self.assertEqual(detector.scores(frame, pose)[1], 0)
                pose.points[11] = (.48, .64)
                self.assertGreater(detector.scores(frame, pose)[1], .09)


class EngineAgreementTests(unittest.TestCase):
    def run_engine(
        self, in_hand_scores: list[float], times: list[float], *, no_person_at: int | None = None, **options: object,
    ) -> list[float | None]:
        frame = np.zeros((48, 48, 3), np.uint8)
        with desk_runtime_module() as desk_runtime:
            pose = pose_of(desk_runtime)
            predictor = Mock(bad_threshold=.44, complete_pairs=True)
            predictor.predict.return_value = (
                np.array([1., 0., 0., 0.], dtype=np.float32),
                np.zeros(4, dtype=np.float32),
                {"has_face": True, "has_hips": False, "has_3d": True},
            )
            detector = Mock()
            detector.scores.side_effect = [(.9, score) for score in in_hand_scores]
            with patch.multiple(desk_runtime, Pure3DHybridPredictor=Mock(return_value=predictor),
                                PhoneDetector=Mock(return_value=detector), DeskLandmarker=Mock()), \
                    patch.object(desk_runtime, "time", Mock(monotonic=Mock(side_effect=times))):
                engine = desk_runtime.DeskCameraEngine(Path("."), Path("."), video=True, **options)
                return [
                    engine.predict_pose(frame, None if index == no_person_at else pose).phone_in_hand_agreement
                    for index in range(len(in_hand_scores))
                ]

    def test_default_rule_needs_a_full_window_of_strong_hits(self) -> None:
        config = PhoneEvidenceConfig()
        scores = [config.min_score + .1] * config.window
        times = [.5 * i for i in range(config.window)]
        result = self.run_engine(scores, times)
        self.assertEqual(result, [None] * (config.window - 1) + [1.0])

    def test_two_of_three_is_not_enough(self) -> None:
        self.assertEqual(self.run_engine([.8, 0., .8, .8], [0., .5, 1., 1.5]), [None] * 4)

    def test_a_score_above_the_adapter_threshold_but_below_the_floor_does_not_count(self) -> None:
        config = PhoneEvidenceConfig()
        weak = (.09 + config.min_score) / 2
        self.assertEqual(self.run_engine([weak] * config.window, [.5 * i for i in range(config.window)]),
                         [None] * config.window)

    def test_a_gap_in_capture_drops_the_earlier_samples(self) -> None:
        config = PhoneEvidenceConfig()
        scores = [.9] * (config.window + 1)
        times = [.5 * i for i in range(config.window - 1)] + [10.0, 10.5]
        result = self.run_engine(scores, times)
        self.assertTrue(all(value is None for value in result))

    def test_no_person_drops_the_collected_samples(self) -> None:
        config = PhoneEvidenceConfig()
        count = config.window + 2
        scores = [.9] * count
        # Person lost on the 4th frame: the earlier hits are gone and the window must fill again.
        result = self.run_engine(scores, [.5 * i for i in range(count)], no_person_at=3)
        self.assertTrue(all(value is None for value in result))
        # Without the loss the same stream does report agreement.
        clean = self.run_engine(scores, [.5 * i for i in range(count)])
        self.assertIsNotNone(clean[-1])

    def test_the_rule_is_configurable(self) -> None:
        loose = PhoneEvidenceConfig(min_score=.1, window=3, min_hits=2)
        result = self.run_engine([.8, 0., .8, .8], [0., .5, 1., 1.5], phone_evidence=loose)
        self.assertEqual(result, [None, None, None, 2 / 3])  # the latest two samples must both hit


class EngineWiringTests(unittest.TestCase):
    def test_the_model_builds_its_engine_with_the_environment_settings(self) -> None:
        from backend.vision import desk_camera

        env = {"DESK_PHONE_IN_HAND_MIN_SCORE": "0.4", "DESK_PHONE_AGREEMENT_WINDOW": "8",
               "DESK_PHONE_AGREEMENT_MIN_HITS": "7"}
        with desk_runtime_module() as desk_runtime, patch.dict("os.environ", env), \
                patch.object(desk_runtime, "DeskCameraEngine") as engine, \
                patch.object(desk_camera, "ensure_model", return_value=Path("pose.task")):
            desk_camera._engine()  # pyright: ignore[reportPrivateUsage]
        self.assertEqual(engine.call_args.kwargs["phone_evidence"], PhoneEvidenceConfig(0.4, 8, 7))


class Pure3DPanningTests(unittest.TestCase):
    def test_pure3d_features_are_invariant_across_pan_yaw_and_translation(self) -> None:
        from backend.vision.desk_geometry import rotation_y
        from backend.vision.desk_pure3d_geometry import extract_pure3d_features, fit_pure3d_calibration

        # Synthetic upright upper-body 3D skeleton in MediaPipe world coords (+x right, +y down, +z away)
        world = np.zeros((15, 3), dtype=np.float32)
        world[0] = [0.0, -0.60, -0.10]   # nose
        world[1] = [0.03, -0.63, -0.09]  # l_eye
        world[2] = [-0.03, -0.63, -0.09] # r_eye
        world[3] = [0.08, -0.61, 0.00]   # l_ear
        world[4] = [-0.08, -0.61, 0.00]  # r_ear
        world[7] = [0.18, -0.35, 0.00]   # l_sh
        world[8] = [-0.18, -0.35, 0.00]  # r_sh
        vis = np.ones(15, dtype=np.float32)

        cal = fit_pure3d_calibration(world, vis, complete_pairs=True)
        feat_ref, _ = extract_pure3d_features(world, vis, calibration=cal, complete_pairs=True)
        for pan_deg in (-82.0, -40.0, 40.0, 82.0, 145.0):
            rot = rotation_y(float(np.deg2rad(pan_deg)))
            world_rot = (world @ rot.T) + np.array([[0.35, -0.12, 0.80]], dtype=np.float32)
            feat_rot, _ = extract_pure3d_features(world_rot, vis, calibration=cal, complete_pairs=True)
            self.assertLess(float(np.max(np.abs(feat_rot - feat_ref))), 1e-4, f"drift at pan={pan_deg}")


if __name__ == "__main__":
    unittest.main()
