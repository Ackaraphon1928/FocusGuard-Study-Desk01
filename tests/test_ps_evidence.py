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
        self.transport = httpx.MockTransport(self.respond)
        self.queue = self.open_queue()
        self.forbidden: dict[str, str] | None = None
        self.not_ready = False
        self.put_statuses: list[int] = []
        self.dispute_statuses: list[int] = []
        self.active = homework().model_copy(update={"state": S.ACTIVE})
        self.clock = T0
        self.evidence = EvidenceCapture(queue=self.queue, now=lambda: self.clock, codec=PillowCodec())

    def open_queue(self) -> UploadQueue:
        client = AuthenticatedClient("https://device.example", token="")
        client.set_httpx_client(httpx.Client(base_url="https://device.example", transport=self.transport))
        queue = UploadQueue(Path(self.tmp.name) / "queue", client, "desk", s3=httpx.Client(transport=self.transport))
        self.addCleanup(queue.close)
        return queue

    def respond(self, request: httpx.Request) -> httpx.Response:
        self.events.append(request)
        if request.method == "PUT":
            return httpx.Response(self.put_statuses.pop(0) if self.put_statuses else 200)
        if request.url.path.endswith("/dispute"):
            return httpx.Response(self.dispute_statuses.pop(0) if self.dispute_statuses else 204)
        if self.not_ready:
            return httpx.Response(409, json={"detail": "This desk is not ready for evidence photos yet"})
        if self.forbidden is not None:
            return httpx.Response(403, json=self.forbidden)
        return httpx.Response(200, json={
            "put_url": f"https://media.example/photo-{len(self.events)}.jpg", "max_bytes": 524_288,
        })

    def calls(self) -> list[str]:
        return [
            "dispute" if event.url.path.endswith("/dispute") else "create" if event.method == "POST" else "put"
            for event in self.events
        ]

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

    def test_dispute_before_upload_sends_dispute_after_create(self):
        photo = self.episode()
        self.evidence.dispute(photo.evidence_id, "It's a calculator", T0)
        self.queue.run_once(T0 + timedelta(seconds=8))
        self.assertEqual(self.calls(), ["create", "put", "dispute"])
        self.assertTrue(self.events[2].url.path.endswith(f"/{photo.evidence_id}/dispute"))
        self.assertEqual(json.loads(self.events[2].content), {"note": "It's a calculator"})
        self.assertNotIn("disputed", json.loads(self.events[0].content))
        self.assertNotIn("note", json.loads(self.events[0].content))
        self.assertEqual(list(self.queue.root.rglob("*.jpg")), [])

    def test_queued_dispute_survives_restart(self):
        photo = self.episode()
        self.evidence.dispute(photo.evidence_id, "A calculator", T0)
        self.queue.close()
        reopened = self.open_queue()
        self.assertTrue(reopened.get_evidence(photo.evidence_id).dispute_pending)
        reopened.run_once(T0 + timedelta(seconds=8))
        self.assertEqual(self.calls(), ["create", "put", "dispute"])
        self.assertEqual(json.loads(self.events[2].content), {"note": "A calculator"})

    def test_dispute_retried_until_204(self):
        photo = self.episode()
        self.evidence.dispute(photo.evidence_id, "A calculator", T0)
        self.dispute_statuses = [503, 500]
        self.queue.run_once(T0 + timedelta(seconds=8))
        self.assertEqual(self.calls(), ["create", "put", "dispute"])
        self.assertEqual(list(self.queue.root.rglob("*.jpg")), [])  # the file goes once the PUT and create succeeded
        row = self.queue.get_evidence(photo.evidence_id)
        self.assertTrue(row.uploaded and row.dispute_pending)
        self.queue.run_once(T0 + timedelta(seconds=8, milliseconds=500))  # inside the backoff
        self.assertEqual(len(self.events), 3)
        self.queue.run_once(T0 + timedelta(seconds=11))
        self.queue.run_once(T0 + timedelta(seconds=20))
        self.assertEqual(self.calls(), ["create", "put", "dispute", "dispute", "dispute"])
        self.assertFalse(self.queue.get_evidence(photo.evidence_id).dispute_pending)
        self.queue.run_once(T0 + timedelta(minutes=10))
        self.assertEqual(len(self.events), 5)  # done: nothing more is sent

    def test_a_failed_put_does_not_register_the_photo_again(self):
        photo = self.episode()
        self.put_statuses = [503]
        self.queue.run_once(T0 + timedelta(seconds=8))
        self.assertTrue(self.queue.get_evidence(photo.evidence_id).created)
        self.assertEqual(len(list(self.queue.root.rglob("*.jpg"))), 1)
        self.queue.run_once(T0 + timedelta(seconds=20))
        self.assertEqual(self.calls(), ["create", "put", "put"])
        self.assertEqual(self.events[1].url, self.events[2].url)
        self.assertEqual(list(self.queue.root.rglob("*.jpg")), [])

    def test_an_expired_upload_url_is_registered_again(self):
        """The frozen API only gives a fresh URL from createEvidence, which the cloud accepts again."""
        photo = self.episode()
        self.put_statuses = [403]
        self.queue.run_once(T0 + timedelta(seconds=8))
        self.queue.run_once(T0 + timedelta(seconds=20))
        self.assertEqual(self.calls(), ["create", "put", "create", "put"])
        self.assertTrue(self.queue.get_evidence(photo.evidence_id).uploaded)

    def test_an_old_upload_url_is_registered_again_before_use(self):
        photo = self.episode()
        self.put_statuses = [503]
        self.queue.run_once(T0 + timedelta(seconds=8))
        self.queue.run_once(T0 + timedelta(minutes=30))
        self.assertEqual(self.calls(), ["create", "put", "create", "put"])
        self.assertTrue(self.queue.get_evidence(photo.evidence_id).uploaded)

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
        self.forbidden = {"detail": "This kind of evidence photo is off"}
        self.queue.run_once(T0 + timedelta(seconds=8))
        self.queue.run_once(T0 + timedelta(minutes=10))
        self.assertEqual(len(self.events), 1)
        self.assertEqual(list(self.queue.root.rglob("*.jpg")), [])
        self.assertEqual(self.evidence.list(self.active), [])

    def test_other_403s_keep_the_photo_and_retry(self):
        photo = self.episode()
        self.forbidden = {"message": "The security token included in the request is expired"}
        self.queue.run_once(T0 + timedelta(seconds=8))
        self.assertEqual(len(list(self.queue.root.rglob("*.jpg"))), 1)
        self.assertFalse(self.queue.get_evidence(photo.evidence_id).rejected)
        self.forbidden = None
        self.queue.run_once(T0 + timedelta(seconds=20))
        self.assertEqual(self.calls(), ["create", "create", "put"])
        self.assertTrue(self.queue.get_evidence(photo.evidence_id).uploaded)

    def test_a_desk_that_is_not_ready_keeps_the_photo(self):
        photo = self.episode()
        self.forbidden = None
        self.not_ready = True
        self.queue.run_once(T0 + timedelta(seconds=8))
        self.assertFalse(self.queue.get_evidence(photo.evidence_id).rejected)
        self.assertEqual(len(list(self.queue.root.rglob("*.jpg"))), 1)

    def test_finished_journals_are_pruned_after_a_day(self):
        uploaded = self.episode()
        self.queue.run_once(T0 + timedelta(seconds=8))
        rejected = self.episode(T0 + timedelta(minutes=6))
        self.forbidden = {"detail": "This kind of evidence photo is off"}
        self.queue.run_once(T0 + timedelta(minutes=7))
        waiting = self.episode(T0 + timedelta(minutes=12))
        self.forbidden = None
        self.not_ready = True  # never reaches the cloud, so it stays
        self.queue.run_once(T0 + timedelta(hours=23), set())
        self.assertEqual(len(self.queue.evidence_items()), 3)
        self.queue.run_once(T0 + timedelta(hours=25), set())  # the assignment is no longer live
        self.assertEqual([row.ref for row in self.queue.evidence_items()], [waiting.evidence_id])
        self.assertIsNone(self.queue.get_evidence(uploaded.evidence_id))
        self.assertIsNone(self.queue.get_evidence(rejected.evidence_id))

    def test_an_undisputed_dispute_keeps_the_journal(self):
        photo = self.episode()
        self.queue.run_once(T0 + timedelta(seconds=8))
        self.evidence.dispute(photo.evidence_id, "A calculator", T0 + timedelta(hours=26))
        self.dispute_statuses = [503]
        self.queue.run_once(T0 + timedelta(hours=26), set())
        self.assertIsNotNone(self.queue.get_evidence(photo.evidence_id))  # a pending dispute is never pruned

    def test_a_long_assignment_keeps_its_cap_and_its_photos(self):
        for index in range(20):
            self.assertIsNotNone(self.episode(T0 + timedelta(minutes=6 * index)))
        self.queue.run_once(T0 + timedelta(hours=2), {"a1"})
        self.assertTrue(all(row.uploaded for row in self.queue.evidence_items()))
        day3 = T0 + timedelta(days=3)
        self.queue.run_once(day3, {"a1"})  # still live: nothing is pruned, however old
        self.assertEqual(len(self.queue.evidence_items()), 20)
        self.assertEqual(len(self.evidence.list(self.active)), 20)
        self.assertIsNone(self.episode(day3))  # the 21st is still refused
        self.queue.run_once(day3, set())  # the assignment ended and a day has passed
        self.assertEqual(self.queue.evidence_items(), [])

    def test_nothing_is_pruned_when_the_live_assignments_are_unknown(self):
        self.episode()
        self.queue.run_once(T0 + timedelta(seconds=8))
        self.queue.run_once(T0 + timedelta(days=3))
        self.assertEqual(len(self.queue.evidence_items()), 1)

    def test_unsent_photos_are_never_pruned(self):
        photo = self.episode()
        self.not_ready = True
        self.queue.run_once(T0 + timedelta(days=3), set())
        self.assertIsNotNone(self.queue.get_evidence(photo.evidence_id))
