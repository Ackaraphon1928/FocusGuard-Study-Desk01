"""Phone evidence from normal and wide local camera frames."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

import numpy as np
from numpy.typing import NDArray

from backend.vision.phone import PhoneDetector


def detection(width: int, height: int, origin_y: int = 0, score: float = .8) -> SimpleNamespace:
    return SimpleNamespace(
        bounding_box=SimpleNamespace(width=width, height=height, origin_y=origin_y),
        categories=[SimpleNamespace(category_name="cell phone", score=score)],
    )


class PhoneDetectorTests(TestCase):
    def setUp(self) -> None:
        self.phone = PhoneDetector.__new__(PhoneDetector)
        self.phone.mp = SimpleNamespace(
            Image=lambda *, image_format, data: data,
            ImageFormat=SimpleNamespace(SRGB=1),
        )
        self.phone.detector = Mock()

    def test_standard_frame_uses_original_image_once(self) -> None:
        image = np.zeros((96, 160, 3), dtype=np.uint8)
        self.phone.detector.detect.return_value = SimpleNamespace(detections=[detection(25, 40)])
        self.assertEqual(self.phone.detect(image), .8)
        self.phone.detector.detect.assert_called_once()
        self.assertIs(self.phone.detector.detect.call_args.args[0], image)

    def test_wide_frame_can_find_phone_at_right_edge_with_second_padding(self) -> None:
        image = np.zeros((48, 240, 3), dtype=np.uint8)
        image[12:36, 204:] = 255

        def detect_tile(tile: NDArray[np.uint8]) -> SimpleNamespace:
            self.assertEqual(tile.shape[1], 84)
            if tile.shape[0] == 96 and np.any(tile[:, -1]):
                return SimpleNamespace(detections=[detection(36, 24, origin_y=36)])
            return SimpleNamespace(detections=[])

        self.phone.detector.detect.side_effect = detect_tile
        self.assertEqual(self.phone.detect(image), .8)

    def test_wide_frame_rejects_padding_and_near_full_window_detections(self) -> None:
        self.phone.detector.detect.return_value = SimpleNamespace(detections=[
            detection(30, 10),
            detection(82, 42, origin_y=18),
        ])
        self.assertIsNone(self.phone.detect(np.zeros((48, 240, 3), dtype=np.uint8)))
