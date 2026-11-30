"""The desk crop is below the shoulders, small, in RAM only and never a full frame (spec v3 section 5.4)."""

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

import numpy as np

from backend.parentsense.activity.crop import crop_region, desk_crop
from backend.vision.contract import PosturePrediction

HAS_CV2 = importlib.util.find_spec("cv2") is not None
WIDTH, HEIGHT = 1280, 720


def prediction(*, keypoints=None, box=None, detected: bool = True) -> PosturePrediction:
    return PosturePrediction(
        label="GOOD", confidence=0.9, person_detected=detected, person_count=1 if detected else 0,
        person_box=box, keypoints=keypoints, calibrating=False, model="test",
    )


SHOULDERS = {
    "left_shoulder": (0.40, 0.35), "right_shoulder": (0.62, 0.36), "left_wrist": (0.35, 0.80), "right_wrist": (0.66, 0.78),
}


def frame() -> np.ndarray:
    rng = np.random.default_rng(1)
    return rng.integers(0, 256, size=(HEIGHT, WIDTH, 3), dtype=np.uint8)  # noise: the worst case for JPEG size


class RegionTests(unittest.TestCase):
    def test_crop_below_shoulders(self) -> None:
        x0, y0, x1, y1 = crop_region((HEIGHT, WIDTH, 3), prediction(keypoints=SHOULDERS)) or (0, 0, 0, 0)
        self.assertGreaterEqual(y0, 0.36 * HEIGHT)  # below the lower shoulder
        self.assertEqual(y1, HEIGHT)
        self.assertLessEqual(x0, 0.35 * WIDTH - 0.09 * WIDTH)  # both hands plus a 10 % margin
        self.assertGreaterEqual(x1, 0.66 * WIDTH + 0.09 * WIDTH)

    def test_never_the_full_frame(self) -> None:
        for p in (prediction(keypoints=SHOULDERS), prediction(box=(0.2, 0.1, 0.8, 0.9)), prediction()):
            region = crop_region((HEIGHT, WIDTH, 3), p)
            assert region is not None
            self.assertGreater(region[1], 0.2 * HEIGHT)

    def test_without_keypoints_the_lower_part_of_the_person_box(self) -> None:
        region = crop_region((HEIGHT, WIDTH, 3), prediction(box=(0.2, 0.1, 0.8, 0.9)))
        assert region is not None
        self.assertGreaterEqual(region[1], (0.9 - 0.6 * 0.8) * HEIGHT - 1)
        self.assertEqual(region[3], HEIGHT)

    def test_without_geometry_the_lower_half(self) -> None:
        self.assertEqual(crop_region((HEIGHT, WIDTH, 3), prediction()), (0, HEIGHT // 2, WIDTH, HEIGHT))

    def test_a_tiny_region_falls_back_to_the_lower_half(self) -> None:
        low = {"left_shoulder": (0.5, 0.99), "right_shoulder": (0.5, 0.995)}
        self.assertEqual(crop_region((HEIGHT, WIDTH, 3), prediction(keypoints=low)), (0, HEIGHT // 2, WIDTH, HEIGHT))

    def test_no_person_gives_no_region(self) -> None:
        self.assertIsNone(crop_region((HEIGHT, WIDTH, 3), prediction(detected=False)))
        self.assertIsNone(crop_region((HEIGHT, WIDTH, 3), None))


@unittest.skipUnless(HAS_CV2, "Optional OpenCV is not installed")
class EncodingTests(unittest.TestCase):
    def decode(self, data: bytes) -> np.ndarray:
        import cv2

        image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        assert image is not None
        return image

    def test_crop_is_small_and_below_the_shoulders(self) -> None:
        jpeg = desk_crop(frame(), prediction(keypoints=SHOULDERS))
        assert jpeg is not None
        self.assertTrue(jpeg.startswith(b"\xff\xd8"))
        height, width = self.decode(jpeg).shape[:2]
        self.assertLessEqual(max(height, width), 640)
        # The crop is the region below the shoulders, resized: its aspect ratio is the region's.
        x0, y0, x1, y1 = crop_region((HEIGHT, WIDTH, 3), prediction(keypoints=SHOULDERS)) or (0, 0, 1, 1)
        self.assertAlmostEqual(width / height, (x1 - x0) / (y1 - y0), delta=0.02)

    def test_the_encoded_size_follows_the_target_when_it_can(self) -> None:
        smooth = np.full((HEIGHT, WIDTH, 3), 90, dtype=np.uint8)
        smooth[::40] = 200
        jpeg = desk_crop(smooth, prediction(keypoints=SHOULDERS))
        assert jpeg is not None
        self.assertLessEqual(len(jpeg), 40_000)

    def test_no_person_gives_no_crop(self) -> None:
        self.assertIsNone(desk_crop(frame(), prediction(detected=False)))
        self.assertIsNone(desk_crop(frame(), None))

    def test_a_crop_is_never_written_to_disk(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            previous = tempfile.tempdir
            tempfile.tempdir = directory  # any tempfile use would land here
            try:
                self.assertIsNotNone(desk_crop(frame(), prediction(keypoints=SHOULDERS)))
            finally:
                tempfile.tempdir = previous
            self.assertEqual(list(Path(directory).iterdir()), [])
            self.assertEqual(os.listdir(directory), [])


if __name__ == "__main__":
    unittest.main()
