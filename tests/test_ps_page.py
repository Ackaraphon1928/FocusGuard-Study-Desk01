import importlib.util
import unittest
from io import BytesIO

import numpy as np
from PIL import Image, ImageDraw

from backend.parentsense.handin.page import PageRejected, find_page, has_face, page_jpeg
from tests.test_ps_crop import PillowCodec


class OversizedCodec(PillowCodec):
    def encode(self, image: np.ndarray, quality: int) -> bytes:
        return b"x" * (10 * 1024 * 1024 + 1)


class PageTests(unittest.TestCase):
    def test_page_jpeg_resizes_before_encoding(self) -> None:
        image = np.full((2500, 1500, 3), 255, np.uint8)
        encoded = page_jpeg(image, PillowCodec())
        self.assertLessEqual(len(encoded), 10 * 1024 * 1024)
        with Image.open(BytesIO(encoded)) as jpeg:
            self.assertEqual(jpeg.size, (1200, 2000))

    def test_page_jpeg_rejects_oversized_output(self) -> None:
        image = np.zeros((100, 100, 3), np.uint8)
        with self.assertRaises(PageRejected):
            page_jpeg(image, OversizedCodec())


@unittest.skipUnless(importlib.util.find_spec("cv2"), "OpenCV is an optional vision extra")
class OpenCvPageTests(unittest.TestCase):
    def test_find_page(self) -> None:
        corners = ((95, 73), (382, 91), (365, 297), (77, 310))
        frame = Image.new("RGB", (480, 320))
        ImageDraw.Draw(frame).polygon(corners, fill="white")
        page = find_page(np.array(frame))
        self.assertIsNotNone(page)
        assert page is not None
        for actual, expected in zip(page.corners, corners, strict=True):
            self.assertLessEqual(np.linalg.norm(np.array(actual) - expected), 5)
        self.assertIsNone(find_page(np.zeros((320, 480, 3), np.uint8)))

    def test_has_face_blank(self) -> None:
        self.assertFalse(has_face(np.full((200, 250, 3), 255, np.uint8)))
