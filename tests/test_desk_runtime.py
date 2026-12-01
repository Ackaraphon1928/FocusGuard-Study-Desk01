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


class PanCalibrationFeaturesTests(unittest.TestCase):
    def test_uncalibrated_pan_keeps_the_zero_cal_position_prior(self) -> None:
        """A panning camera without calibration sees the same features the demo's adapter was trained on."""
        points = np.array([
            (.50, .30), (.53, .27), (.47, .27), (.57, .29), (.43, .29), (.52, .35), (.48, .35),
            (.64, .50), (.36, .50), (.68, .70), (.32, .70), (.62, .85), (.38, .85), (.60, 1.1), (.40, 1.1),
        ], np.float32)
        visibility = np.array([.99] * 9 + [.8] * 4 + [0., 0.], np.float32)
        world = np.zeros((15, 3), np.float32)
        world[:, :2] = (points - (.5, .5)) * (.8, -.8)
        with desk_runtime_module() as runtime:
            fixed, _ = runtime.desk_features(points, visibility, world, 640, 360, None, fixed_camera=True)
            panning, _ = runtime.desk_features(points, visibility, world, 640, 360, None, fixed_camera=False)
        self.assertTrue(np.any(fixed[-2:] != 0))
        np.testing.assert_array_equal(panning, fixed)

    def test_calibrated_pan_uses_the_same_features_as_a_fixed_camera(self) -> None:
        from backend.vision.desk_camera import DeskPostureModel

        frame = np.zeros((48, 48, 3), np.uint8)
        with desk_runtime_module() as runtime:
            pose = pose_of(runtime)
            base = Mock()
            base.predict.return_value = (np.array([1., 0., 0., 0.]), np.zeros(4), 0.)
            adapter = Mock(phone_threshold=.09)
            adapter.predict.return_value = np.array([1., 0., 0., 0.])
            detector = Mock()
            detector.scores.return_value = (0., 0.)
            with patch.multiple(runtime, OmniGeoLifterONNX=Mock(return_value=base),
                                DeskPostureAdapter=Mock(return_value=adapter),
                                PhoneDetector=Mock(return_value=detector), DeskLandmarker=Mock()), \
                    patch.object(runtime, "desk_features", wraps=runtime.desk_features) as features:
                engine = runtime.DeskCameraEngine(Path("."), Path("."))
                model = DeskPostureModel("front", engine=engine)
                model.configure_camera(pan=False, profile="pi")
                model.start_calibration()
                engine.calibration_frames = 1
                engine.predict_pose(frame, pose)
                fixed_features = adapter.predict.call_args.args[0].copy()
                baseline = model.export_calibration()
                model.configure_camera(pan=True, profile="pi")
                model.load_calibration(baseline)
                model.suspend()  # a hold can briefly suspend classification without a pulse
                engine.predict_pose(frame, pose)
                self.assertEqual(model.calibration_status()["status"], "ready")
                np.testing.assert_array_equal(adapter.predict.call_args.args[0], fixed_features)

                model.invalidate_pan_calibration()
                self.assertEqual(model.calibration_status()["status"], "needed")
                engine.predict_pose(frame, pose)
                self.assertFalse(features.call_args.kwargs["fixed_camera"])
                self.assertIsNone(engine.calibration)
                model.start_calibration()
                engine.predict_pose(frame, pose)
                self.assertTrue(features.call_args.kwargs["fixed_camera"])
                np.testing.assert_array_equal(adapter.predict.call_args.args[0], fixed_features)

    def test_fixed_camera_record_is_restored_only_while_the_camera_is_fixed(self) -> None:
        from backend.vision.desk_camera import DeskPostureModel

        frame = np.zeros((48, 48, 3), np.uint8)
        with desk_runtime_module() as runtime:
            pose = pose_of(runtime)
            base = Mock()
            base.predict.return_value = (np.array([1., 0., 0., 0.]), np.zeros(4), 0.)
            adapter = Mock(phone_threshold=.09)
            adapter.predict.return_value = np.array([1., 0., 0., 0.])
            detector = Mock()
            detector.scores.return_value = (0., 0.)
            with patch.multiple(runtime, OmniGeoLifterONNX=Mock(return_value=base),
                                DeskPostureAdapter=Mock(return_value=adapter),
                                PhoneDetector=Mock(return_value=detector), DeskLandmarker=Mock()):
                engine = runtime.DeskCameraEngine(Path("."), Path("."))
                model = DeskPostureModel("front", engine=engine)
                model.configure_camera(pan=False, profile="pi")
                model.start_calibration()
                engine.calibration_frames = 1
                engine.predict_pose(frame, pose)
                legacy = dict(model.export_calibration(), schema="focusguard.desk-calibration.v1", pan=False)

                model.configure_camera(pan=True, profile="pi")
                with self.assertRaisesRegex(ValueError, "Calibrate upright again"):
                    model.load_calibration(legacy)
                self.assertEqual(model.calibration_status()["status"], "ready")  # untouched by the refused load

                model.configure_camera(pan=False, profile="pi")
                model.invalidate_pan_calibration()
                model.load_calibration(legacy)
                self.assertEqual(model.calibration_status()["status"], "ready")


class EngineAgreementTests(unittest.TestCase):
    def run_engine(
        self, in_hand_scores: list[float], times: list[float], *, no_person_at: int | None = None, **options: object,
    ) -> list[float | None]:
        frame = np.zeros((48, 48, 3), np.uint8)
        with desk_runtime_module() as desk_runtime:
            pose = pose_of(desk_runtime)
            base = Mock()
            base.predict.return_value = (np.array([1., 0., 0., 0.]), np.zeros(4), 0.)
            adapter = Mock(phone_threshold=.09)
            adapter.predict.return_value = np.array([1., 0., 0., 0.])
            detector = Mock()
            detector.scores.side_effect = [(.9, score) for score in in_hand_scores]
            with patch.multiple(desk_runtime, OmniGeoLifterONNX=Mock(return_value=base),
                                DeskPostureAdapter=Mock(return_value=adapter),
                                PhoneDetector=Mock(return_value=detector), DeskLandmarker=Mock()), \
                    patch.object(desk_runtime, "desk_features", return_value=(
                        np.zeros(76), {"has_face": True, "is_side_view": False},
                    )), patch.object(desk_runtime, "time", Mock(monotonic=Mock(side_effect=times))):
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


if __name__ == "__main__":
    unittest.main()
