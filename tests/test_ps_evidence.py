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
from parentsense_contracts.activity import ActivityLabel
from parentsense_contracts.family import EvidencePhotoRules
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
        self.rules = EvidencePhotoRules(off_task=True, posture=False)
        self.capturing = False
        self.forbidden = False
        self.active = homework().model_copy(update={"state": S.ACTIVE})
        self.evidence = EvidenceCapture(
            rules_at_start=lambda: self.rules, frames=lambda: np.full((1500, 1600, 3), 200, np.uint8),
            queue=self.queue, codec=PillowCodec(), capturing=lambda: self.capturing,
        )

    def respond(self, request: httpx.Request) -> httpx.Response:
        self.events.append(request)
        if request.method == "PUT":
            return httpx.Response(200)
        if request.url.path.endswith("/dispute"):
            return httpx.Response(204)
        if self.forbidden:
            return httpx.Response(403)
        return httpx.Response(200, json={"put_url": "https://media.example/photo.jpg", "max_bytes": 524_288})

    def episode(self, at=T0):
        return self.evidence.on_episode(self.active, ActivityLabel.PHONE_IN_USE, at)

    def test_kind_off_no_photo(self):
        self.rules = EvidencePhotoRules()
        self.assertIsNone(self.episode())
        self.assertEqual(list(self.queue.root.rglob("*.jpg")), [])

    def test_rate_limits(self):
        self.assertIsNotNone(self.episode())
        self.assertIsNone(self.episode(T0 + timedelta(minutes=2)))
        for index in range(1, 20):
            self.assertIsNotNone(self.episode(T0 + timedelta(minutes=6 * index)))
        self.assertIsNone(self.episode(T0 + timedelta(hours=3)))

    def test_rules_fixed_at_start(self):
        self.evidence.begin(self.active)
        self.rules = EvidencePhotoRules()
        self.assertIsNotNone(self.episode())
        self.active = homework("next").model_copy(update={"state": S.ACTIVE})
        self.assertIsNone(self.episode())

    def test_never_when_paused_or_capturing(self):
        self.active = self.active.model_copy(update={"state": S.PAUSED})
        self.assertIsNone(self.episode())
        self.active = self.active.model_copy(update={"state": S.ACTIVE})
        self.capturing = True
        self.assertIsNone(self.episode())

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
