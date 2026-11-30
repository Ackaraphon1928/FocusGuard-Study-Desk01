"""The privacy gates of evidence capture: when a photo may exist at all (CLAUDE.md privacy boundary)."""

from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from backend.models import EventRecord
from backend.parentsense.lifecycle import AssignmentManager
from backend.parentsense.evidence.capture import EvidenceCapture
from backend.parentsense.evidence.observer import EvidenceObserver
from backend.parentsense.uploads.queue import EvidenceUpload, UploadQueue
from backend.vision.contract import PosturePrediction
from backend.vision.service import DeskFrame
from parentsense_contracts.activity import ActivityLabel
from parentsense_contracts.evidence import EvidenceKind
from parentsense_contracts.family import EvidencePhotoRules
from tests.test_ps_crop import PillowCodec
from tests.test_ps_ledger import make_input, verdict
from tests.test_ps_lifecycle import LifecycleCase, T0, homework


def desk() -> DeskFrame:
    prediction = PosturePrediction(
        label="GOOD", confidence=0.9, person_detected=True, person_count=1, person_box=None,
        keypoints=None, calibrating=False, model="test",
    )
    return DeskFrame(image=np.full((300, 400, 3), 90, np.uint8), prediction=prediction, captured=0.0, luma=90.0)


def posture_event(label: str, at, *, mode: str = "hardware") -> EventRecord:
    return {  # type: ignore[typeddict-item]
        "id": f"e-{label}-{at.isoformat()}", "event_type": label, "severity": "warning", "message": label,
        "timestamp": at.isoformat(), "mode": mode, "vision_source": "hardware_camera", "vision_input": None,
    }


class ObserverCase(LifecycleCase):
    def setUp(self) -> None:
        super().setUp()
        self.manager = AssignmentManager(self.store, self.clock, auto_start=False)  # tests start assignments themselves
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.queue = UploadQueue(Path(tmp.name) / "queue", None, "desk001")
        self.addCleanup(self.queue.close)
        self.rules = EvidencePhotoRules(off_task=True, posture=True)
        self.capturing = False
        self.hardware = True
        self.capture = EvidenceCapture(queue=self.queue, now=lambda: T0, codec=PillowCodec())
        self.observer = self.make_observer()
        self.observer.start()
        self.add(homework())

    def make_observer(self) -> EvidenceObserver:
        observer = EvidenceObserver(
            self.capture, self.manager, self.store, rules=lambda: self.rules, desk=desk,
            capturing=lambda: self.capturing, hardware=lambda: self.hardware,
        )
        self.manager.on_transition(observer.on_transition)
        return observer

    def photos(self) -> list[EvidenceUpload]:
        self.observer.close()
        return self.queue.evidence_items()

    def run_seconds(self, start: int, count: int) -> None:
        for second in range(start, start + count):
            self.manager.tick(T0 + timedelta(seconds=second), make_input(present=True))

    def check(self, label: ActivityLabel, second: int) -> None:
        """What the activity router does: grab the frame, apply the verdict to the ledger, then confirm."""
        self.observer.check_frame()
        v = verdict(label, second)
        self.manager.record_verdict(v)
        self.observer.confirm(v)

    def off_task_episode(self, label: ActivityLabel = ActivityLabel.PHONE_IN_USE, start: int = 0) -> None:
        self.run_seconds(start, 60)
        self.check(label, start)
        self.check(label, start + 60)  # the confirming verdict closes a 60 s off-task run


class OffTaskTests(ObserverCase):
    def test_confirming_verdict_queues_exactly_one_photo(self) -> None:
        self.manager.start("a1", T0)
        self.run_seconds(0, 60)
        self.check(ActivityLabel.PHONE_IN_USE, 0)  # the opening verdict alone proves nothing
        self.check(ActivityLabel.PHONE_IN_USE, 60)
        self.run_seconds(60, 60)
        self.check(ActivityLabel.PHONE_IN_USE, 120)  # the same episode, inside the 5 minute limit
        rows = self.photos()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0].photo.kind, rows[0].photo.label), (EvidenceKind.off_task, "PHONE_IN_USE"))
        self.assertEqual(rows[0].photo.assignment_id, "a1")

    def test_on_task_verdicts_leave_no_photo(self) -> None:
        self.manager.start("a1", T0)
        self.off_task_episode(ActivityLabel.WRITING)
        self.assertEqual(self.photos(), [])

    def test_no_photo_before_the_assignment_is_active(self) -> None:
        self.off_task_episode()  # self time or a scheduled assignment: no window
        self.assertEqual(self.photos(), [])

    def test_no_photo_while_paused(self) -> None:
        self.manager.start("a1", T0)
        self.manager.pause("a1", T0)
        self.off_task_episode()
        self.assertEqual(self.photos(), [])

    def test_a_pause_between_the_frame_and_the_verdict_drops_the_photo(self) -> None:
        self.manager.start("a1", T0)
        self.run_seconds(0, 60)
        self.check(ActivityLabel.PHONE_IN_USE, 0)
        self.observer.check_frame()
        v = verdict(ActivityLabel.PHONE_IN_USE, 60)
        self.manager.record_verdict(v)
        self.manager.pause("a1", T0 + timedelta(seconds=60))
        self.observer.confirm(v)
        self.assertEqual(self.photos(), [])

    def test_no_photo_while_a_hand_in_is_being_captured(self) -> None:
        self.manager.start("a1", T0)
        self.capturing = True
        self.off_task_episode()
        self.assertEqual(self.photos(), [])

    def test_no_photo_outside_hardware_mode(self) -> None:
        self.manager.start("a1", T0)
        self.hardware = False
        self.off_task_episode()
        self.assertEqual(self.photos(), [])

    def test_kind_off_at_assignment_start_means_no_photo(self) -> None:
        self.rules = EvidencePhotoRules(off_task=False, posture=True)
        self.manager.start("a1", T0)
        self.off_task_episode()
        self.assertEqual(self.photos(), [])

    def test_a_second_episode_after_five_minutes_gets_its_own_photo(self) -> None:
        self.manager.start("a1", T0)
        self.off_task_episode()
        self.run_seconds(120, 400)
        self.check(ActivityLabel.WRITING, 120)  # closes the first run
        self.off_task_episode(start=520)
        rows = self.photos()
        self.assertEqual(len(rows), 2)
        self.assertEqual(len({row.episode for row in rows}), 2)

    def test_ledger_run_must_end_on_the_verdict_second(self) -> None:
        """The match is start + seconds == the verdict's second; a verdict that closes nothing is no episode."""
        self.manager.start("a1", T0)
        self.run_seconds(0, 60)
        self.check(ActivityLabel.PHONE_IN_USE, 0)
        self.check(ActivityLabel.HEAD_DOWN, 60)  # a different label does not bracket the span
        self.assertEqual(self.photos(), [])


class PostureTests(ObserverCase):
    def test_a_posture_event_queues_one_photo_per_episode(self) -> None:
        self.manager.start("a1", T0)
        self.observer.handle(posture_event("POSTURE_WARNING", T0))
        self.observer.handle(posture_event("POSTURE_WARNING", T0 + timedelta(seconds=30)))
        self.observer.handle(posture_event("POSTURE_WARNING", T0 + timedelta(minutes=7)))  # same episode
        rows = self.photos()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0].photo.kind, rows[0].photo.label), (EvidenceKind.posture, "POSTURE_WARNING"))

    def test_a_new_episode_after_the_limit_gets_a_photo(self) -> None:
        self.manager.start("a1", T0)
        self.observer.handle(posture_event("POSTURE_WARNING", T0))
        self.observer.on_posture("GOOD")
        self.observer.handle(posture_event("POSTURE_WARNING", T0 + timedelta(minutes=6)))
        self.assertEqual(len(self.photos()), 2)

    def test_nothing_in_self_time_or_when_paused(self) -> None:
        self.observer.handle(posture_event("LEAN_WARNING", T0))  # no assignment
        self.manager.start("a1", T0)
        self.manager.pause("a1", T0)
        self.observer.handle(posture_event("LEAN_WARNING", T0 + timedelta(minutes=10)))
        self.assertEqual(self.photos(), [])

    def test_nothing_while_capturing_or_outside_hardware_mode(self) -> None:
        self.manager.start("a1", T0)
        self.capturing = True
        self.observer.handle(posture_event("LEAN_WARNING", T0))
        self.capturing = False
        self.observer.handle(posture_event("LEAN_WARNING", T0 + timedelta(minutes=10), mode="simulator"))
        self.hardware = False
        self.observer.handle(posture_event("LEAN_WARNING", T0 + timedelta(minutes=20)))
        self.assertEqual(self.photos(), [])

    def test_other_events_are_ignored(self) -> None:
        self.manager.start("a1", T0)
        self.observer.handle(posture_event("NOISE_WARNING", T0))
        self.assertEqual(self.photos(), [])


class RulesFixedAtStartTests(ObserverCase):
    def test_a_rules_change_mid_assignment_does_not_apply(self) -> None:
        self.rules = EvidencePhotoRules(off_task=False, posture=True)
        self.manager.start("a1", T0)
        self.rules = EvidencePhotoRules(off_task=True, posture=False)  # the guardian edits the rules
        self.observer.handle(posture_event("POSTURE_WARNING", T0))  # still allowed by the start snapshot
        self.off_task_episode()  # still not allowed
        rows = self.photos()
        self.assertEqual([row.photo.kind for row in rows], [EvidenceKind.posture])

    def test_resuming_from_a_pause_keeps_the_snapshot(self) -> None:
        self.rules = EvidencePhotoRules(off_task=False, posture=True)
        self.manager.start("a1", T0)
        self.manager.pause("a1", T0 + timedelta(seconds=1))
        self.rules = EvidencePhotoRules(off_task=True, posture=False)
        self.manager.resume("a1", T0 + timedelta(seconds=2))
        self.observer.handle(posture_event("POSTURE_WARNING", T0 + timedelta(seconds=3)))
        self.assertEqual([row.photo.kind for row in self.photos()], [EvidenceKind.posture])

    def test_the_snapshot_survives_a_restart(self) -> None:
        self.rules = EvidencePhotoRules(off_task=False, posture=True)
        self.manager.start("a1", T0)
        self.observer.close()  # the worker has persisted the snapshot
        self.rules = EvidencePhotoRules()
        restarted = self.make_observer()
        restarted.start()
        restarted.handle(posture_event("POSTURE_WARNING", T0))
        restarted.close()
        self.assertEqual([row.photo.kind for row in self.queue.evidence_items()], [EvidenceKind.posture])

    def test_a_restart_without_a_snapshot_fails_closed(self) -> None:
        self.manager.start("a1", T0)
        self.observer.close()
        self.store.set_kv("evidence_rules:a1", "not json")
        self.rules = EvidencePhotoRules(off_task=True, posture=True)
        restarted = self.make_observer()
        restarted.start()
        restarted.handle(posture_event("POSTURE_WARNING", T0))
        restarted.close()
        self.assertEqual(self.queue.evidence_items(), [])


class PhoneHintTests(ObserverCase):
    """A local phone-in-hand hint never makes an evidence photo; only a cloud (tier 3) verdict can."""

    def service(self, vision, *, now_second: int = 60):
        import random
        from dataclasses import replace
        from unittest.mock import MagicMock

        from backend.engine import FocusGuardEngine
        from backend.parentsense.activity.router import ActivityRouter, NoEnforcement
        from backend.parentsense.activity.scheduler import CheckScheduler
        from backend.parentsense.activity.service import ActivityService
        from backend.parentsense.evidence.observer import EvidenceActivityRouter
        from backend.storage import Store

        store = Store(":memory:")
        self.addCleanup(store.close)
        engine = FocusGuardEngine(store, mode="hardware", now=T0.timestamp())
        scheduler = CheckScheduler(rules=lambda: None, rng=random.Random(1))
        router = EvidenceActivityRouter(
            self.observer, engine=engine, manager=self.manager, publishers=None, scheduler=scheduler,
            enforcement=NoEnforcement(), context=lambda: MagicMock(),
        )
        assert isinstance(router, ActivityRouter)
        at = T0 + timedelta(seconds=now_second)
        hinted = lambda: replace(desk(), phone_in_hand_agreement=1.0)  # noqa: E731
        self.observer._desk = hinted  # pyright: ignore[reportPrivateUsage]
        return ActivityService(
            scheduler=scheduler, router=router, vision=vision, desk=self.observer.check_frame,
            manager=self.manager, rules=lambda: None, now=lambda: at, hint_desk=hinted,
        ), scheduler, at, MagicMock()

    def run_check(self, service, scheduler, at, sensors) -> None:
        from unittest.mock import patch

        request = scheduler.request_now(at, cmd_id="peek")
        with patch("backend.parentsense.activity.service.desk_crop", return_value=b"crop"), \
                patch("backend.parentsense.activity.service.vision_context"):
            service._run(request, "a1", sensors)  # pyright: ignore[reportPrivateUsage]

    def test_a_hint_without_the_cloud_leaves_no_photo(self) -> None:
        self.manager.start("a1", T0)
        self.run_seconds(0, 120)
        service, scheduler, at, sensors = self.service(None, now_second=60)
        self.run_check(service, scheduler, at, sensors)
        self.assertEqual(self.photos(), [])

    def test_the_same_check_with_a_cloud_verdict_does_leave_one(self) -> None:
        from unittest.mock import MagicMock

        self.manager.start("a1", T0)
        self.run_seconds(0, 60)
        vision = MagicMock()
        vision.check.side_effect = lambda crop, request, *a, **k: verdict(ActivityLabel.PHONE_IN_USE, 0)
        service, scheduler, at, sensors = self.service(vision, now_second=0)
        self.run_check(service, scheduler, at, sensors)
        scheduler.closed(scheduler.open_check or "")
        self.run_seconds(60, 1)
        vision.check.side_effect = lambda crop, request, *a, **k: verdict(ActivityLabel.PHONE_IN_USE, 60)
        service, scheduler, at, sensors = self.service(vision, now_second=60)
        self.run_check(service, scheduler, at, sensors)
        self.assertEqual(len(self.photos()), 1)
