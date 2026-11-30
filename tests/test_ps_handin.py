from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from backend.parentsense.handin.capture import CaptureUnavailable
from backend.parentsense.handin.manager import HandinManager, MethodUnavailable
from backend.parentsense.handin.page import PageCrop, PageRejected
from backend.parentsense.handin.sync import HandinSync
from backend.parentsense.lifecycle import AssignmentConflict
from backend.parentsense.uploads.queue import UploadQueue
from parentsense_contracts.assignment import HandinMethod
from tests.test_ps_crop import PillowCodec
from tests.test_ps_ledger import make_input
from tests.test_ps_lifecycle import DUE, S, T0, LifecycleCase, homework


class HandinTests(LifecycleCase):
    def setUp(self) -> None:
        super().setUp()
        self.holding_pan = False
        self.frame = np.full((2100, 1000, 3), 255, np.uint8)
        self.has_face = False
        self.page: PageCrop | None = PageCrop(self.frame, ((0, 0), (999, 0), (999, 2099), (0, 2099)))
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        sync = HandinSync(self.manager, UploadQueue(Path(tmp.name) / "queue", None, ""), "")
        self.addCleanup(sync.close)
        self.handin = HandinManager(
            self.manager,
            sync=sync,
            hold_pan=self.hold_pan,
            release=self.release,
            page_detector=lambda _: self.page,
            face_detector=lambda _: self.has_face,
            codec=PillowCodec(),
        )

    def hold_pan(self) -> None:
        self.holding_pan = True

    def release(self) -> None:
        self.holding_pan = False

    def begin_photo(self) -> str:
        self.add(homework())
        self.manager.start("a1", T0)
        return self.handin.begin("a1", HandinMethod.photo, T0).handin_id

    def test_face_rejected(self) -> None:
        handin_id = self.begin_photo()
        self.has_face = True
        with self.assertRaisesRegex(PageRejected, "^Keep faces out of the camera view"):
            self.handin.capture(handin_id, self.frame, T0)
        self.assertEqual(self.handin.get(handin_id).pages, 0)

    def test_capture_without_page_outline_matches_preview(self) -> None:
        handin_id = self.begin_photo()
        self.page = None
        self.frame[:1000] = 0
        preview = self.handin.preview(lambda: self.frame)
        self.assertEqual(self.handin.capture(handin_id, self.frame, T0).pages, 1)
        self.assertEqual(self.handin.page(handin_id, 1), preview)

    def test_face_rejected_without_page_outline(self) -> None:
        handin_id = self.begin_photo()
        self.page = None
        self.has_face = True
        with self.assertRaisesRegex(PageRejected, "^Keep faces out of the camera view"):
            self.handin.capture(handin_id, self.frame, T0)
        self.assertEqual(self.handin.get(handin_id).pages, 0)

    def test_capture_requires_a_frame_and_caps_pages(self) -> None:
        handin_id = self.begin_photo()
        with self.assertRaises(CaptureUnavailable):
            self.handin.capture(handin_id, None, T0)
        for number in range(1, 6):
            self.assertEqual(self.handin.capture(handin_id, self.frame, T0).pages, number)
        self.assertTrue(self.handin.page(handin_id, 1).startswith(b"\xff\xd8"))
        with self.assertRaises(AssignmentConflict):
            self.handin.capture(handin_id, self.frame, T0)
        self.handin.delete_page(handin_id, 1)
        self.assertEqual(self.handin.get(handin_id).pages, 4)

    def test_double_handin(self) -> None:
        self.begin_photo()
        with self.assertRaises(AssignmentConflict):
            self.handin.begin("a1", HandinMethod.photo, T0)
        self.assertEqual(self.state(), S.HANDIN_PENDING)
        self.assertEqual(sum(t.to_state is S.HANDIN_PENDING for t in self.seen), 1)

    def test_late_window_closed(self) -> None:
        self.add(homework(allow_late=True))
        self.manager.tick(DUE, make_input(present=False))
        with self.assertRaisesRegex(AssignmentConflict, r"^The late window has closed\.$"):
            self.handin.begin("a1", HandinMethod.photo, DUE + timedelta(hours=25))
        self.assertFalse(self.holding_pan)

    def test_file_method_rejected(self) -> None:
        with self.assertRaisesRegex(MethodUnavailable, "^File hand-in arrives in a later update$"):
            self.handin.begin("a1", HandinMethod.file, T0)

    def test_cancel_returns(self) -> None:
        handin_id = self.begin_photo()
        self.handin.capture(handin_id, self.frame, T0)
        self.handin.cancel("a1", T0)
        self.assertEqual(self.state(), S.ACTIVE)
        self.assertFalse(self.holding_pan)
        with self.assertRaises(LookupError):
            self.handin.page(handin_id, 1)

    def test_cancel_from_paused_resumes_assignment(self) -> None:
        self.add(homework())
        self.manager.start("a1", T0)
        self.manager.pause("a1", T0)
        self.handin.begin("a1", HandinMethod.photo, T0)
        self.handin.cancel("a1", T0)
        self.assertEqual(self.state(), S.ACTIVE)

    def test_cancel_late_handin_then_due_tick(self) -> None:
        self.add(homework(allow_late=True))
        self.manager.tick(DUE, make_input(present=False))
        self.handin.begin("a1", HandinMethod.photo, DUE)
        self.handin.cancel("a1", DUE)
        self.manager.tick(DUE + timedelta(seconds=1), make_input(present=False))
        self.assertEqual(self.state(), S.OVERDUE)

    def test_mark_done_does_not_open_capture(self) -> None:
        self.add(homework())
        self.manager.start("a1", T0)
        view = self.handin.begin("a1", HandinMethod.mark_done, T0)
        self.assertFalse(self.holding_pan)
        self.assertEqual(self.handin.submit(view.handin_id, "Finished", None, T0).status, "queued")
