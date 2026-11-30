import time
from datetime import timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx

from backend.parentsense.cloud.device_client import AuthenticatedClient
from backend.parentsense.handin.manager import HandinManager
from backend.parentsense.handin.sync import HandinSync
from backend.parentsense.lifecycle import AssignmentConflict
from backend.parentsense.uploads.queue import UploadQueue
from backend.parentsense.views import HandinView
from parentsense_contracts.assignment import HandinMethod
from parentsense_contracts.handin import Completion, HandinVerdict
from parentsense_contracts.mqtt import HandinResultMessage
from parentsense_contracts.shadow import Decision
from tests.test_ps_lifecycle import LifecycleCase, S, T0, homework


class UploadTests(LifecycleCase):
    def setUp(self) -> None:
        super().setUp()
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "parentsense" / "queue"
        self.requests: list[httpx.Request] = []
        self.offline = False
        self.fail_second_page = False
        self.add(homework())
        self.manager.start("a1", T0)
        self.manager.begin_handin("a1", T0)
        transport = httpx.MockTransport(self.respond)
        self.client = AuthenticatedClient("https://device.example", token="")
        self.http = httpx.Client(base_url="https://device.example", transport=transport)
        self.client.set_httpx_client(self.http)
        self.s3 = httpx.Client(transport=transport)
        self.addCleanup(self.http.close)
        self.addCleanup(self.s3.close)
        self.queue = UploadQueue(self.root, self.client, "desk001", s3=self.s3)
        self.sync = HandinSync(self.manager, self.queue, "desk001")

    def respond(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host == "s3.example":
            second = self.fail_second_page and request.url.path.endswith("-2.jpg")
            return httpx.Response(503 if self.offline or second else 200)
        if request.url.path.endswith("/submit"):
            return httpx.Response(202, json={"status": "CHECKING"})
        body = json.loads(request.content)
        return httpx.Response(200, json={
            "handin_id": "cloud-id",
            "uploads": [
                {"name": file["name"], "put_url": f"https://s3.example/{file['name']}", "max_bytes": 1024}
                for file in body["files"]
            ],
        })

    def submit(self, method: HandinMethod = HandinMethod.photo, *, count: int = 1) -> None:
        pages = (b"synthetic JPEG",) * count if method is HandinMethod.photo else ()
        view = HandinView(
            handin_id="local-id", assignment_id="a1", method=method, pages=len(pages),
            status="queued", error=None, verdict=None,
        )
        self.sync.submit(view, 1, pages, None, None)

    def result(self, handin_id: str = "cloud-id") -> HandinResultMessage:
        return HandinResultMessage(
            event_id=str(uuid4()), thing_id="desk001", assignment_id="a1", attempt=1,
            ts=T0, source="hardware", clock_synced=True,
            verdict=HandinVerdict(
                handin_id=handin_id, method=HandinMethod.photo, confidence=1,
                matches_subject="YES", material=None, completion=Completion.COMPLETE,
                evidence=None, reuse_suspected=False, late=False,
            ),
        )

    def test_upload_then_delete(self) -> None:
        self.submit()
        paths = list(self.root.rglob("*.jpg"))
        self.assertEqual(len(paths), 1)
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)
        self.assertEqual(paths[0].stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.queue.run_once(T0), 1)
        self.assertEqual([request.method for request in self.requests], ["POST", "PUT", "POST"])
        upload = self.requests[1]
        self.assertEqual(upload.headers["content-length"], str(len(upload.content)))
        self.assertEqual(upload.headers["content-type"], "image/jpeg")
        self.assertFalse(paths[0].exists())
        self.assertEqual(self.sync.get("local-id").status, "checking")

    def test_upload_failure_retries(self) -> None:
        self.submit()
        self.offline = True
        self.assertEqual(self.queue.run_once(T0), 0)
        self.assertEqual(len(list(self.root.rglob("*.jpg"))), 1)
        view = self.sync.get("local-id")
        self.assertEqual((view.status, view.error), ("failed", "Couldn't upload. Retrying."))
        self.assertEqual(self.state(), S.HANDIN_PENDING)
        self.assertEqual(self.queue.run_once(T0 + timedelta(seconds=1)), 0)
        self.offline = False
        self.assertEqual(self.queue.run_once(T0 + timedelta(seconds=2)), 1)

    def test_result_after_cancel(self) -> None:
        self.submit()
        self.queue.run_once(T0)
        self.sync.cancel("a1", T0)
        self.sync.on_result(self.result(), T0)
        self.assertEqual(self.state(), S.ACTIVE)

    def test_resumes_remaining_pages_after_restart(self) -> None:
        self.submit(count=2)
        self.fail_second_page = True
        self.assertEqual(self.queue.run_once(T0), 0)
        self.assertEqual([path.name for path in self.root.rglob("*.jpg")], ["local-id-2.jpg"])
        self.fail_second_page = False
        reopened = UploadQueue(self.root, self.client, "desk001", s3=self.s3)
        self.assertEqual(reopened.run_once(T0 + timedelta(seconds=2)), 1)
        sent = [request.url.path for request in self.requests if request.method == "PUT"]
        self.assertEqual(sent, ["/local-id-1.jpg", "/local-id-2.jpg", "/local-id-2.jpg"])
        self.assertEqual(list(self.root.rglob("*.jpg")), [])

    def test_result_submitted_once(self) -> None:
        self.submit()
        self.queue.run_once(T0)
        self.sync.on_result(self.result("another-id"), T0)
        self.assertEqual(self.state(), S.HANDIN_PENDING)
        result = self.result()
        self.sync.on_result(result, T0)
        self.sync.on_result(result, T0)
        self.assertEqual(self.state(), S.SUBMITTED)
        self.assertEqual(self.sync.get("local-id").verdict, result.verdict)
        self.assertEqual(sum(t.to_state == S.SUBMITTED for t in self.seen), 1)

    def test_redo_note_remains_on_the_decided_attempt(self) -> None:
        self.submit()
        self.queue.run_once(T0)
        self.sync.on_result(self.result(), T0)
        decision = Decision(action="REDO", due_by=T0 + timedelta(hours=3), note="Show the working for Q5")
        self.manager.apply_decision("a1", decision, T0)
        self.assertEqual(self.state(), S.SCHEDULED)
        self.assertEqual(self.sync.get("local-id").decision, decision)
        self.assertIsNone(self.manager.handin_decision("a1", 2))

    def test_mark_done_replaces_failed_photo_without_reopening_the_window(self) -> None:
        handin = HandinManager(self.manager, sync=self.sync, hold_pan=lambda: None, release=lambda: None)
        self.submit()
        self.offline = True
        self.queue.run_once(T0)
        draft = handin.begin("a1", HandinMethod.mark_done, T0)
        self.assertIsNone(self.sync.get("local-id"))
        self.assertEqual(list(self.root.rglob("*.jpg")), [])
        self.assertEqual(self.state(), S.HANDIN_PENDING)
        with self.assertRaises(AssignmentConflict):
            handin.begin("a1", HandinMethod.mark_done, T0)
        self.assertEqual(handin.submit(draft.handin_id, None, None, T0).status, "queued")

    def test_mark_done(self) -> None:
        self.submit(HandinMethod.mark_done)
        self.assertEqual(self.queue.run_once(T0), 1)
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(json.loads(self.requests[0].content)["method"], "mark_done")
        self.assertEqual(list(self.root.rglob("*.jpg")), [])

    def test_checking_requests_a_replay_after_a_minute(self) -> None:
        self.submit(HandinMethod.mark_done)
        self.assertEqual(self.queue.run_once(T0), 1)
        self.queue.run_once(T0 + timedelta(seconds=59))
        self.assertEqual(len(self.requests), 1)
        self.queue.run_once(T0 + timedelta(minutes=1))
        self.assertTrue(self.requests[-1].url.path.endswith("/cloud-id/submit"))

    def test_worker_sleeps_until_something_is_due(self) -> None:
        runs: list[int] = []
        real = self.queue.run_once
        self.queue.run_once = lambda *args: (runs.append(1), real(*args))[1]  # type: ignore[method-assign]
        self.sync.start(lambda: T0)
        self.addCleanup(self.sync.close)
        time.sleep(1.5)
        self.assertLessEqual(len(runs), 2)  # no polling when nothing is queued
        self.submit(HandinMethod.mark_done)
        deadline = time.monotonic() + 3
        while not self.requests and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(len(self.requests), 1)  # woken by the new item, not by a timer
        settled = len(runs)
        time.sleep(1.5)
        self.assertLessEqual(len(runs) - settled, 1)  # the next replay is a minute away

    def test_next_due_follows_the_backoff(self) -> None:
        self.assertEqual(self.queue.next_due(T0), 300)
        self.submit()
        self.assertEqual(self.queue.next_due(T0), 1)  # due now, never a busy loop
        self.offline = True
        self.queue.run_once(T0)
        self.assertEqual(self.queue.next_due(T0), 2)
        self.assertEqual(self.queue.next_due(T0 + timedelta(seconds=1)), 1)

    def test_decided_hand_in_journals_are_pruned_after_a_day(self) -> None:
        self.submit()
        self.queue.run_once(T0)
        self.sync.on_result(self.result(), T0)
        self.queue.run_once(T0 + timedelta(hours=23), set())
        self.assertIsNotNone(self.sync.get("local-id"))
        self.queue.run_once(T0 + timedelta(hours=25), {"a1"})  # the assignment is still live
        self.assertIsNotNone(self.sync.get("local-id"))
        self.queue.run_once(T0 + timedelta(hours=25), set())
        self.assertIsNone(self.sync.get("local-id"))
        self.assertEqual([path for path in self.root.iterdir() if path.is_dir()], [])
