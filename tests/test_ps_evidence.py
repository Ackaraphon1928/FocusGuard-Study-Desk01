import json
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import httpx
import numpy as np
from PIL import Image

from backend.parentsense.cloud.device_client import AuthenticatedClient
from backend.parentsense.evidence.capture import EvidenceCapture
from backend.parentsense.uploads.queue import UploadQueue
from parentsense_contracts.evidence import EvidenceKind
from tests.test_ps_crop import PillowCodec
from tests.test_ps_lifecycle import S, T0, homework


class EvidenceTests(TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.events: list[httpx.Request] = []
        transport = httpx.MockTransport(self.respond)
        client = AuthenticatedClient("https://device.example", token="")
        client.set_httpx_client(httpx.Client(base_url="https://device.example", transport=transport))
        self.queue = UploadQueue(Path(self.tmp.name) / "queue", client, "desk", s3=httpx.Client(transport=transport))
        self.addCleanup(self.queue.close)
        self.forbidden = False
        self.active = homework().model_copy(update={"state": S.ACTIVE})
        self.clock = T0
        self.evidence = EvidenceCapture(queue=self.queue, now=lambda: self.clock, codec=PillowCodec())

    def respond(self, request: httpx.Request) -> httpx.Response:
        self.events.append(request)
        if request.method == "PUT":
            return httpx.Response(200)
        if request.url.path.endswith("/dispute"):
            return httpx.Response(204)
        if self.forbidden:
            return httpx.Response(403)
        return httpx.Response(200, json={"put_url": "https://media.example/photo.jpg", "max_bytes": 524_288})

    def episode(self, at=T0, kind=EvidenceKind.off_task):
        self.clock = at
        return self.evidence.capture(
            "a1", 1, kind, "PHONE_IN_USE", at, np.full((1500, 1600, 3), 200, np.uint8),
        )

    def test_notice_and_upload_delay_count_from_when_the_photo_is_saved(self):
        # The frame was captured 5 s before the photo existed (the vision round trip).
        self.clock = T0 + timedelta(seconds=5)
        photo = self.evidence.capture(
            "a1", 1, EvidenceKind.off_task, "PHONE_IN_USE", T0, np.full((1500, 1600, 3), 200, np.uint8),
        )
        self.assertEqual(self.evidence.list(self.active)[0].notice_seconds_left, 8)
        self.clock = T0 + timedelta(seconds=12)
        self.assertEqual(self.evidence.list(self.active)[0].notice_seconds_left, 1)
        self.assertEqual(self.queue.run_once(T0 + timedelta(seconds=12)), 0)
        self.assertEqual(self.events, [])
        self.queue.run_once(T0 + timedelta(seconds=13))
        self.assertEqual(self.events[0].method, "POST")
        self.clock = T0 + timedelta(seconds=13)
        self.assertEqual(self.evidence.list(self.active)[0].notice_seconds_left, 0)
        self.assertIsNotNone(photo)

    def test_notice_ends_when_disputed(self):
        photo = self.episode()
        self.evidence.dispute(photo.evidence_id, "A calculator", T0)
        self.assertEqual(self.evidence.list(self.active)[0].notice_seconds_left, 0)

    def test_rate_limits(self):
        self.assertIsNotNone(self.episode())
        self.assertIsNone(self.episode(T0 + timedelta(minutes=2)))
        for index in range(1, 20):
            self.assertIsNotNone(self.episode(T0 + timedelta(minutes=6 * index)))
        self.assertIsNone(self.episode(T0 + timedelta(hours=3)))

    def test_one_photo_per_episode(self):
        self.assertIsNotNone(self.evidence.capture(
            "a1", 1, EvidenceKind.posture, "POSTURE_WARNING", T0, np.full((600, 600, 3), 9, np.uint8), episode="e1",
        ))
        self.assertIsNone(self.evidence.capture(
            "a1", 1, EvidenceKind.posture, "POSTURE_WARNING", T0 + timedelta(minutes=9),
            np.full((600, 600, 3), 9, np.uint8), episode="e1",
        ))

    def test_dispute_before_upload(self):
        photo = self.episode()
        self.evidence.dispute(photo.evidence_id, "It's a calculator", T0)
        self.queue.run_once(T0 + timedelta(seconds=8))
        self.assertEqual([event.method for event in self.events], ["POST", "POST", "PUT"])
        self.assertTrue(self.events[1].url.path.endswith("/dispute"))
        self.assertEqual(json.loads(self.events[1].content), {"note": "It's a calculator"})

    def test_file_deleted_after_upload(self):
        photo = self.episode()
        image = self.evidence.image(photo.evidence_id)
        self.assertLessEqual(len(image), 524_288)
        with Image.open(BytesIO(image)) as jpeg:
            self.assertEqual(jpeg.size, (1280, 1200))
        self.queue.run_once(T0 + timedelta(seconds=8))
        self.assertEqual(list(self.queue.root.rglob("*.jpg")), [])
        self.assertEqual(self.evidence.list(self.active)[0].uploaded, True)

    def test_opt_out_discards_photo_and_ends_retry(self):
        self.episode()
        self.forbidden = True
        self.queue.run_once(T0 + timedelta(seconds=8))
        self.queue.run_once(T0 + timedelta(minutes=10))
        self.assertEqual(len(self.events), 1)
        self.assertEqual(list(self.queue.root.rglob("*.jpg")), [])
        self.assertEqual(self.evidence.list(self.active), [])
