"""The desk crop is below the shoulders, small, in RAM only and never a full frame (spec v3 section 5.4)."""

import importlib.util
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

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
        self.assertGreaterEqual(y0, (0.36 + 0.03) * HEIGHT - 1)  # a margin below the lower shoulder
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


class PillowCodec:
    """A stand-in for the OpenCV codec (Pillow is in the dev group), so encoding is tested in CI."""

    def __init__(self) -> None:
        self.qualities: list[int] = []

    def resize(self, image: np.ndarray, size: tuple[int, int]) -> np.ndarray:
        rgb = Image.fromarray(np.ascontiguousarray(image[:, :, ::-1]))
        return np.ascontiguousarray(np.asarray(rgb.resize(size, Image.Resampling.BOX))[:, :, ::-1])

    def encode(self, image: np.ndarray, quality: int) -> bytes:
        self.qualities.append(quality)
        out = io.BytesIO()
        Image.fromarray(np.ascontiguousarray(image[:, :, ::-1])).save(out, format="JPEG", quality=quality)
        return out.getvalue()


def decode(data: bytes) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(data)).convert("RGB"))


class EncodingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.codec = PillowCodec()

    def crop(self, image: np.ndarray, p: PosturePrediction | None) -> bytes | None:
        return desk_crop(image, p, self.codec)

    def test_crop_is_small_and_below_the_shoulders(self) -> None:
        jpeg = self.crop(frame(), prediction(keypoints=SHOULDERS))
        assert jpeg is not None
        self.assertTrue(jpeg.startswith(b"\xff\xd8"))
        height, width = decode(jpeg).shape[:2]
        self.assertLessEqual(max(height, width), 640)
        self.assertEqual(max(height, width), 640)  # the 1280 px frame is scaled down, not cropped small
        # The crop is the region below the shoulders, resized: its aspect ratio is the region's.
        x0, y0, x1, y1 = crop_region((HEIGHT, WIDTH, 3), prediction(keypoints=SHOULDERS)) or (0, 0, 1, 1)
        self.assertAlmostEqual(width / height, (x1 - x0) / (y1 - y0), delta=0.02)

    def test_a_small_region_is_not_resized(self) -> None:
        small = np.full((240, 320, 3), 100, dtype=np.uint8)
        jpeg = self.crop(small, prediction())
        assert jpeg is not None
        self.assertEqual(decode(jpeg).shape[:2], (120, 320))

    def test_the_encoded_size_follows_the_target_when_it_can(self) -> None:
        smooth = np.full((HEIGHT, WIDTH, 3), 90, dtype=np.uint8)
        smooth[::40] = 200
        jpeg = self.crop(smooth, prediction(keypoints=SHOULDERS))
        assert jpeg is not None
        self.assertLessEqual(len(jpeg), 40_000)
        self.assertEqual(self.codec.qualities, [75])

    def test_an_oversized_crop_is_re_encoded_once_at_the_lower_quality(self) -> None:
        jpeg = self.crop(frame(), prediction(keypoints=SHOULDERS))  # noise does not compress
        assert jpeg is not None
        self.assertEqual(self.codec.qualities, [75, 60])

    def test_no_person_gives_no_crop(self) -> None:
        self.assertIsNone(self.crop(frame(), prediction(detected=False)))
        self.assertIsNone(self.crop(frame(), None))
        self.assertEqual(self.codec.qualities, [])

    def test_a_crop_is_never_written_to_disk(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            previous = tempfile.tempdir
            tempfile.tempdir = directory  # any tempfile use would land here
            try:
                with patch("builtins.open", side_effect=AssertionError("a crop must not be written")):
                    self.assertIsNotNone(self.crop(frame(), prediction(keypoints=SHOULDERS)))
            finally:
                tempfile.tempdir = previous
            self.assertEqual(list(Path(directory).iterdir()), [])
            self.assertEqual(os.listdir(directory), [])


@unittest.skipUnless(HAS_CV2, "Optional OpenCV is not installed")
class Cv2EncodingTests(unittest.TestCase):
    """The real OpenCV path, where OpenCV is installed (the Pi, a developer laptop)."""

    def test_the_default_codec_makes_a_small_jpeg(self) -> None:
        import cv2

        smooth = np.full((HEIGHT, WIDTH, 3), 90, dtype=np.uint8)
        smooth[::40] = 200
        jpeg = desk_crop(smooth, prediction(keypoints=SHOULDERS))
        assert jpeg is not None
        image = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
        assert image is not None
        self.assertLessEqual(max(image.shape[:2]), 640)
        self.assertLessEqual(len(jpeg), 40_000)

    def test_no_person_gives_no_crop(self) -> None:
        self.assertIsNone(desk_crop(frame(), prediction(detected=False)))


if __name__ == "__main__":
    unittest.main()
