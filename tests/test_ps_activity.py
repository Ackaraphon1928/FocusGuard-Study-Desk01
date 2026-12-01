"""Activity verdicts in the engine, the router and the enforcement policy (spec v3 section 5)."""

import random
import threading
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import numpy as np

from backend.engine import ACTIVITY_SOURCE, FocusGuardEngine
from backend.events import EventType
from backend.parentsense.activity.client import unclear
from backend.parentsense.activity.enforcement import EnforcementPolicy
from backend.parentsense.activity.router import ActivityRouter, NoEnforcement
from backend.parentsense.activity.scheduler import CheckRequest, CheckScheduler
from backend.parentsense.activity.service import ActivityService
from backend.parentsense.inputs import camera_dark
from backend.storage import Store
from backend.vision.contract import PosturePrediction
from backend.vision.service import DeskFrame
from parentsense_contracts.activity import ActivityLabel, CheckTrigger, Verdict
from parentsense_contracts.family import AgeProfile, SpotChecks, default_rules
from parentsense_contracts.ledger import LedgerCategory, UnverifiedReason

from tests import test_ps_api, test_ps_lifecycle, test_ps_runtime
from tests.test_engine import observed_desk
from tests.test_ps_ledger import make_input
from tests.test_ps_ledger import state as ps_state

WRITING = {
    "activity": "WRITING", "activity_confidence": 0.9, "activity_tier": 3, "activity_check_id": "check-1",
    "phone_parked": False,
}


class EngineActivityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = Store(":memory:")
        self.now = 1_000.0
        self.engine = FocusGuardEngine(self.store, mode="hardware", now=self.now)
        self.engine.patch_settings({"lean_warning_seconds": 5, "warning_cooldown_seconds": 600}, self.now)
        self.addCleanup(self.store.close)

    def observe(self, seconds: int = 1, **changes: object) -> None:
        for _ in range(seconds):
            self.now += 1
            self.engine.step(self.now, observed_desk(**changes))

    def activity(self) -> str | None:
        return self.engine.state(self.now)["sensors"]["activity"]

    def verdict(self, activity: str = "WRITING", *, check_id: str = "check-1", captured: float | None = None):
        return self.engine.ingest_internal(
            ACTIVITY_SOURCE, {**WRITING, "activity": activity, "activity_check_id": check_id}, self.now,
            captured=self.now if captured is None else captured, valid_until=self.now + 120,
        )

    def lean_events(self) -> int:
        return sum(1 for e in self.store.events(100, mode="hardware") if e["event_type"] == EventType.LEAN_WARNING)

    def test_activity_lands_in_the_snapshot_and_expires(self) -> None:
        self.observe(2)
        self.assertTrue(self.verdict()["accepted"])
        self.observe()
        sensors = self.engine.state(self.now)["sensors"]
        self.assertEqual(
            (sensors["activity"], sensors["activity_tier"], sensors["activity_check_id"], sensors["phone_parked"]),
            ("WRITING", 3, "check-1", False),
        )
        self.observe(121)
        self.assertIsNone(self.activity())

    def test_a_posture_change_keeps_the_activity(self) -> None:
        self.observe(2)
        self.verdict()
        self.observe(1, posture="LEAN_FORWARD")
        self.observe(1, posture="SLOUCH")
        self.observe(1, posture="GOOD")
        self.assertEqual(self.activity(), "WRITING")

    def test_no_person_or_unknown_posture_clears_it(self) -> None:
        for change in ({"posture": "NO_PERSON", "person_detected": False}, {"confidence": 0.2}):
            with self.subTest(change=change):
                self.observe(2)
                self.verdict()
                self.observe()
                self.assertEqual(self.activity(), "WRITING")
                self.observe(1, **change)
                self.assertIsNone(self.activity())
                self.observe(2)

    def test_a_presence_change_clears_it(self) -> None:
        self.observe(2)
        self.verdict()
        self.observe(1, occupied=0)  # the chair says empty; the camera posture is still GOOD
        self.assertEqual(self.engine.state(self.now)["sensors"]["posture"], "GOOD")
        self.assertIsNone(self.activity())

    def test_a_verdict_captured_before_a_clear_is_ignored(self) -> None:
        self.observe(2)
        captured = self.now
        self.observe(1, occupied=0)  # the student left after the crop was taken
        ack = self.verdict(captured=captured)
        self.assertFalse(ack["accepted"])
        self.observe(1, occupied=1)
        self.assertIsNone(self.activity())

    def test_an_older_capture_is_ignored_without_an_error(self) -> None:
        self.observe(2)
        self.verdict("READING", check_id="newer", captured=self.now)
        ack = self.verdict("PHONE_IN_USE", check_id="older", captured=self.now - 30)
        self.assertFalse(ack["accepted"])
        self.assertEqual(self.engine.metrics["invalid_messages"], 0)
        self.observe()
        sensors = self.engine.state(self.now)["sensors"]
        self.assertEqual((sensors["activity"], sensors["activity_check_id"]), ("READING", "newer"))

    def test_fresh_writing_quiets_the_lean_hint(self) -> None:
        self.observe(1)
        self.observe(3)
        self.verdict("WRITING")
        self.observe(60, posture="LEAN_FORWARD")
        self.assertEqual(self.activity(), "WRITING")
        self.assertEqual(self.lean_events(), 0)

    def test_a_lean_without_a_fresh_verdict_warns(self) -> None:
        self.observe(1)
        self.observe(3)
        self.observe(60, posture="LEAN_FORWARD")
        self.assertEqual(self.lean_events(), 1)

    def test_other_activities_do_not_quiet_the_lean_hint(self) -> None:
        self.observe(1)
        self.observe(3)
        self.verdict("SCREEN_WORK")
        self.observe(60, posture="LEAN_FORWARD")
        self.assertEqual(self.lean_events(), 1)


def verdict(
    label: ActivityLabel = ActivityLabel.WRITING, captured: datetime = test_ps_lifecycle.T0, *,
    check_id: str = "c1", trigger: CheckTrigger = CheckTrigger.T4, reason: UnverifiedReason | None = None,
) -> Verdict:
    return Verdict(
        check_id=check_id, label=label, confidence=0.9, tier=3, trigger=trigger, captured_at=captured,
        reason=reason,
    )


class RouterCase(test_ps_lifecycle.LifecycleCase):
    """A real manager, ledger and engine under one router; ``T0`` is the assignment's start."""

    def setUp(self) -> None:
        super().setUp()
        self.t0 = test_ps_lifecycle.T0
        store = Store(":memory:")
        self.addCleanup(store.close)
        self.engine = FocusGuardEngine(store, mode="hardware", now=self.t0.timestamp())
        self.add(test_ps_lifecycle.make())
        self.manager.start("a1", self.t0)
        self.scheduler = CheckScheduler(
            rules=lambda: default_rules(AgeProfile.lower_secondary).model_copy(update={"spot_checks": SpotChecks.off}),
            rng=random.Random(3),
        )
        self.publishers = MagicMock()
        self.enforcement = MagicMock()
        self.enforcement.observe.return_value = False
        self.router = ActivityRouter(
            engine=self.engine, manager=self.manager, publishers=self.publishers, scheduler=self.scheduler,
            enforcement=self.enforcement, context=lambda: MagicMock(),
        )

    def at(self, second: float) -> datetime:
        return self.t0 + timedelta(seconds=second)

    def second(self, second: int, *, present: bool = True, occupied: int = 1) -> None:
        """One second of the desk: the engine step and the ledger tick."""
        self.engine.step(self.at(second).timestamp(), observed_desk(occupied=occupied))
        self.manager.tick(self.at(second), make_input(present=present))

    def sensors(self):
        return self.engine.state(self.engine.last_step)["sensors"]


class RouterTests(RouterCase):
    def test_older_verdict_dropped(self) -> None:
        for second in range(1, 31):
            self.second(second)
        newer, older = verdict(captured=self.at(30), check_id="newer"), verdict(captured=self.at(5), check_id="older")
        with patch.object(self.manager, "record_verdict", wraps=self.manager.record_verdict) as recorded:
            self.router.on_verdict(newer, self.at(31))
            self.router.on_verdict(older, self.at(32))
        self.second(32)
        self.assertEqual([call.args[0].check_id for call in recorded.call_args_list], ["newer"])
        self.assertEqual(self.sensors()["activity_check_id"], "newer")
        self.assertEqual(self.publishers.on_verdict.call_count, 1)
        self.assertEqual(self.enforcement.observe.call_count, 1)

    def test_a_verdict_lands_everywhere(self) -> None:
        for second in range(1, 11):
            self.second(second)
        v = verdict(ActivityLabel.READING, self.at(10))
        with patch.object(self.manager, "record_verdict", wraps=self.manager.record_verdict) as recorded:
            self.router.on_verdict(v, self.at(11))
        self.second(11)
        recorded.assert_called_once_with(v)
        self.publishers.on_verdict.assert_called_once()
        self.enforcement.observe.assert_called_once_with(v, self.at(11))
        sensors = self.sensors()
        self.assertEqual((sensors["activity"], sensors["activity_tier"], sensors["activity_check_id"]), ("READING", 3, "c1"))

    def test_presence_change_mid_check(self) -> None:
        for second in range(1, 11):
            self.second(second)
        crop_at = self.at(10)
        self.second(11)
        self.second(12, present=False, occupied=0)  # the student left two seconds after the crop
        self.second(13, present=False, occupied=0)
        self.router.on_verdict(verdict(captured=crop_at), self.at(15))  # the reply arrives later
        self.second(14, present=False, occupied=0)
        self.assertIsNone(self.sensors()["activity"])  # the engine source is cleared
        self.publishers.on_verdict.assert_called_once()  # but the timeline has the verdict
        ledger = self.manager.ledger("a1")
        assert ledger is not None
        self.assertEqual(ledger.provisional_seconds(), 0)  # no span can reach past the presence change
        after = [r for r in ledger.runs() if r.start >= self.at(12)]
        self.assertTrue(after)
        self.assertTrue(all(r.category is LedgerCategory.break_ for r in after))

    def test_off_task_schedules_confirmation(self) -> None:
        self.router.on_verdict(verdict(ActivityLabel.PHONE_IN_USE, self.at(0)), self.at(0))
        opened = []
        for second in range(60):
            request = self.scheduler.tick(self.at(second), True, "GOOD", True)
            if request is not None:
                opened.append((second, request.trigger))
                self.scheduler.closed(request.check_id)
        self.assertEqual(len(opened), 1)
        self.assertIs(opened[0][1], CheckTrigger.T6)
        self.assertTrue(20 <= opened[0][0] <= 30)

    def test_head_down_also_schedules_one(self) -> None:
        self.router.on_verdict(verdict(ActivityLabel.HEAD_DOWN, self.at(0)), self.at(0))
        self.assertIsNotNone(self.scheduler._t6_at)  # pyright: ignore[reportPrivateUsage]

    def test_a_confirmation_verdict_schedules_nothing(self) -> None:
        self.router.on_verdict(verdict(ActivityLabel.PHONE_IN_USE, self.at(0), trigger=CheckTrigger.T6), self.at(0))
        self.assertIsNone(self.scheduler._t6_at)  # pyright: ignore[reportPrivateUsage]

    def test_other_labels_schedule_nothing(self) -> None:
        for label in (ActivityLabel.WRITING, ActivityLabel.OTHER, ActivityLabel.SCREEN_WORK):
            self.router.on_verdict(verdict(label, self.at(0) + timedelta(seconds=label.value.__len__())), self.at(1))
        unknown = unclear(CheckRequest("c9", CheckTrigger.T4, self.at(0)), UnverifiedReason.unclear, self.at(60))
        self.router.on_verdict(unknown, self.at(61))
        self.assertIsNone(self.scheduler._t6_at)  # pyright: ignore[reportPrivateUsage]

    def test_a_failing_part_does_not_stop_the_rest(self) -> None:
        self.publishers.on_verdict.side_effect = RuntimeError("outbox down")
        self.second(1)
        with self.assertLogs("backend.parentsense.activity.router", level="ERROR"):
            self.router.on_verdict(verdict(ActivityLabel.PHONE_IN_USE, self.at(1)), self.at(2))
        self.enforcement.observe.assert_called_once()
        self.assertIsNotNone(self.scheduler._t6_at)  # pyright: ignore[reportPrivateUsage]


class CameraDarkTests(unittest.TestCase):
    def test_dark_only_with_an_occupied_chair_and_a_frame(self) -> None:
        self.assertTrue(camera_dark(10.0, True))
        self.assertFalse(camera_dark(10.0, False))  # an empty dark room is just a room
        self.assertFalse(camera_dark(10.0, None))
        self.assertFalse(camera_dark(None, True))  # no frame is not a dark frame
        self.assertFalse(camera_dark(20.0, True))
        self.assertFalse(camera_dark(120.0, True))


def desk_frame(luma: float) -> DeskFrame:
    prediction = PosturePrediction(
        label="GOOD", confidence=0.9, person_detected=True, person_count=1, person_box=None, keypoints=None,
        calibrating=False, model="test",
    )
    return DeskFrame(np.zeros((8, 8, 3), dtype=np.uint8), prediction, 0.0, luma)


class LocalPhoneCheckTests(RouterCase):
    """A local phone-in-hand hint is tier 2 (spec v3 5.3): it never decides alone, it escalates to tier 3.

    Spec 5.3: tier-2 confidence "is a rule-level score calibrated in E2", and ours is uncalibrated;
    "Everything else escalates to tier 3 (or becomes UNCLEAR without ai_images/budget)". So no
    off-task ledger entry, evidence photo or alert can come from the hint alone.
    """

    def service(self, now: datetime, vision: MagicMock | None, *, hint: bool = True) -> ActivityService:
        frame = replace(desk_frame(120.0), phone_in_hand_agreement=1.0 if hint else None)
        return ActivityService(
            scheduler=self.scheduler, router=self.router, vision=vision, desk=lambda: frame,
            manager=self.manager, rules=lambda: None, now=lambda: now,
        )

    def run_check(self, service: ActivityService, request: CheckRequest) -> Verdict:
        with patch("backend.parentsense.activity.service.desk_crop", return_value=b"crop") as crop:
            service._run(request, "a1", self.sensors())  # pyright: ignore[reportPrivateUsage]
        self.crop = crop
        result = service.status().last
        assert result is not None
        return result

    def test_the_hint_escalates_every_trigger_to_the_cloud(self) -> None:
        self.second(1)
        now = self.at(1)
        for trigger in (CheckTrigger.T4, CheckTrigger.T5, CheckTrigger.T6, CheckTrigger.T1):
            with self.subTest(trigger=trigger):
                vision = MagicMock()
                vision.check.return_value = verdict(ActivityLabel.WRITING, now, trigger=trigger, check_id=f"c-{trigger}")
                service = self.service(now, vision)
                result = self.run_check(service, CheckRequest(f"c-{trigger}", trigger, now))
                vision.check.assert_called_once()
                self.crop.assert_called_once()
                self.assertEqual((result.label, result.tier), (ActivityLabel.WRITING, 3))
                self.scheduler.closed(f"c-{trigger}")

    def test_a_cloud_phone_verdict_after_a_hint_schedules_the_confirmation(self) -> None:
        self.second(1)
        now = self.at(1)
        vision = MagicMock()
        vision.check.return_value = verdict(ActivityLabel.PHONE_IN_USE, now, trigger=CheckTrigger.T1)
        self.run_check(self.service(now, vision), CheckRequest("c1", CheckTrigger.T1, now))
        self.assertIsNotNone(self.scheduler._t6_at)  # pyright: ignore[reportPrivateUsage]

    def test_the_hint_alone_never_makes_an_off_task_verdict(self) -> None:
        self.second(1)
        now = self.at(1)
        for name, vision in (("no cloud bridge", None), ("budget used up", MagicMock())):
            with self.subTest(name):
                service = self.service(now, vision)
                if vision is not None:
                    service._budget_out = now.date()  # pyright: ignore[reportPrivateUsage]
                request = CheckRequest(f"c-{name}", CheckTrigger.T5, now, cmd_id="peek")
                with patch("backend.parentsense.activity.service.desk_crop") as crop:
                    service._run(request, "a1", self.sensors())  # pyright: ignore[reportPrivateUsage]
                crop.assert_not_called()
                result = service.status().last
                assert result is not None
                self.assertIs(result.label, ActivityLabel.UNCLEAR)
                self.assertIs(result.reason, UnverifiedReason.ai_unavailable if vision is None
                              else UnverifiedReason.budget_exhausted)
        self.second(2)
        self.assertNotEqual(self.sensors()["activity"], "PHONE_IN_USE")
        self.assertIsNone(self.scheduler._t6_at)  # pyright: ignore[reportPrivateUsage]
        ledger = self.manager.ledger("a1")
        assert ledger is not None
        self.assertNotIn(LedgerCategory.off_task, {run.category for run in ledger.runs()})

    def test_a_hint_then_a_cloud_confirmation_sounds_the_buzzer(self) -> None:
        """T1 (opened by the hint) and its T6 confirmation, both tier 3 and 20 to 30 s apart."""
        alerts: list[str] = []
        rules = default_rules(AgeProfile.lower_secondary).model_copy(
            update={"spot_checks": SpotChecks.off, "enforcement_buzzer": True},
        )
        router = ActivityRouter(
            engine=self.engine, manager=self.manager, publishers=None, scheduler=self.scheduler,
            enforcement=EnforcementPolicy(rules=lambda: rules, active=lambda: True,
                                          emit=lambda message, _now: alerts.append(message)),
        )
        for second in range(1, 3):
            self.second(second)
        first_at = self.at(2)
        vision = MagicMock()
        vision.check.return_value = verdict(ActivityLabel.PHONE_IN_USE, first_at, trigger=CheckTrigger.T1)
        service = ActivityService(
            scheduler=self.scheduler, router=router, vision=vision,
            desk=lambda: replace(desk_frame(120.0), phone_in_hand_agreement=1.0),
            manager=self.manager, rules=lambda: rules, now=lambda: first_at,
        )
        self.run_check(service, CheckRequest("c1", CheckTrigger.T1, first_at))
        self.scheduler.closed("c1")
        self.assertEqual(alerts, [])  # one verdict never alerts
        confirmation = None
        for offset in range(0, 40):
            confirmation = self.scheduler.tick(first_at + timedelta(seconds=offset), True, "GOOD", True)
            if confirmation is not None:
                break
        assert confirmation is not None
        self.assertIs(confirmation.trigger, CheckTrigger.T6)
        second_at = first_at + timedelta(seconds=offset)
        vision.check.return_value = verdict(
            ActivityLabel.PHONE_IN_USE, second_at, trigger=CheckTrigger.T6, check_id=confirmation.check_id,
        )
        service = ActivityService(
            scheduler=self.scheduler, router=router, vision=vision,
            desk=lambda: replace(desk_frame(120.0), phone_in_hand_agreement=1.0),
            manager=self.manager, rules=lambda: rules, now=lambda: second_at,
        )
        self.run_check(service, confirmation)
        self.assertEqual(alerts, ["Phone away, back to the worksheet."])

    def test_missing_local_agreement_falls_through_to_cloud_vision(self) -> None:
        self.second(1)
        now = self.at(1)
        vision = MagicMock()
        vision.check.return_value = verdict(captured=now)
        service = self.service(now, vision, hint=False)
        self.run_check(service, self.scheduler.request_now(now))
        vision.check.assert_called_once()
        self.assertEqual(service.status().last, vision.check.return_value)

    def test_the_hint_opens_one_check_and_only_with_a_cloud_client(self) -> None:
        self.second(1)
        now = self.at(1)
        for client, expected in ((MagicMock(), 1), (None, 0)):
            with self.subTest(cloud_configured=client is not None):
                self.scheduler = CheckScheduler(rules=lambda: default_rules(AgeProfile.lower_secondary).model_copy(
                    update={"spot_checks": SpotChecks.off}), rng=random.Random(3))
                service = self.service(now, client)
                service._scheduler = self.scheduler  # pyright: ignore[reportPrivateUsage]
                opened: list[CheckRequest] = []
                with patch.object(ActivityService, "_open", side_effect=lambda r, *_: opened.append(r)):
                    for second in range(3):
                        service.tick(now + timedelta(seconds=second), self.runtime_state())
                self.assertEqual(len(opened), expected)
                if opened:
                    self.assertIs(opened[0].trigger, CheckTrigger.T1)

    def runtime_state(self):
        return self.engine.state(self.engine.last_step)


class CheckApiTests(test_ps_api.ApiCase):
    """``POST /api/checks/now`` and ``GET /api/checks/current`` against the real app."""

    def setUp(self) -> None:
        super().setUp()
        self.release = threading.Event()
        self.addCleanup(self.release.set)
        self.sent = threading.Event()
        activity = self.ps.activity
        activity._scheduler._rules = lambda: default_rules(AgeProfile.lower_secondary).model_copy(  # pyright: ignore[reportPrivateUsage]
            update={"spot_checks": SpotChecks.off},
        )
        activity._desk = lambda: desk_frame(120.0)  # pyright: ignore[reportPrivateUsage]
        vision = MagicMock()

        def slow_check(crop: bytes, req: CheckRequest, context: object, assignment_id: str, *, captured_at: datetime):
            self.sent.set()
            self.release.wait(5)
            return verdict(ActivityLabel.WRITING, captured_at, check_id=req.check_id, trigger=req.trigger)

        vision.check.side_effect = slow_check
        activity._vision = vision  # pyright: ignore[reportPrivateUsage]
        patcher = patch("backend.parentsense.activity.service.desk_crop", return_value=b"crop")
        patcher.start()
        self.addCleanup(patcher.stop)

    def settle(self) -> None:
        self.release.set()
        for _ in range(200):
            if self.client.get("/api/checks/current").json()["state"] == "idle":
                return
            threading.Event().wait(0.01)
        self.fail("the check did not finish")

    def test_check_now_api(self) -> None:
        self.assertEqual(self.client.post("/api/checks/now").status_code, 409)  # nothing is running yet
        self.start()
        self.tick(3, desk=True)
        first = self.client.post("/api/checks/now")
        self.assertEqual(first.status_code, 202, first.text)
        self.assertEqual((first.json()["state"], first.json()["trigger"]), ("checking", "T5"))
        self.assertTrue(self.sent.wait(5))
        current = self.client.get("/api/checks/current").json()
        self.assertEqual((current["state"], current["check_id"], current["by_guardian"]), ("sent_to_cloud", first.json()["check_id"], False))
        self.assertTrue(current["ai_images"])
        self.assertEqual(self.client.post("/api/checks/now").status_code, 409)  # one is open
        self.settle()
        done = self.client.get("/api/checks/current").json()
        self.assertEqual((done["state"], done["last"]["label"], done["last"]["tier"]), ("idle", "WRITING", 3))
        self.tick(5, desk=True)
        limited = self.client.post("/api/checks/now")
        self.assertEqual((limited.status_code, limited.json()["detail"]), (429, "Wait a minute before the next check"))
        self.tick(61, desk=True)
        self.assertEqual(self.client.post("/api/checks/now").status_code, 202)

    def test_the_verdict_reaches_the_engine_and_the_ledger(self) -> None:
        self.start()
        self.tick(3, desk=True)
        self.client.post("/api/checks/now")
        self.settle()
        self.tick(2, desk=True)
        sensors = self.client.get("/api/state").json()["sensors"]
        self.assertEqual((sensors["activity"], sensors["activity_tier"]), ("WRITING", 3))

    def test_once_the_budget_is_out_no_crop_is_cut_or_sent_that_day(self) -> None:
        self.start()
        self.tick(3, desk=True)
        vision = self.ps.activity._vision  # pyright: ignore[reportPrivateUsage]
        assert vision is not None
        vision.check.side_effect = lambda crop, req, context, assignment_id, *, captured_at: unclear(
            req, UnverifiedReason.budget_exhausted, captured_at,
        )
        self.assertEqual(self.client.post("/api/checks/now").status_code, 202)
        self.settle()
        status = self.client.get("/api/checks/current").json()
        self.assertEqual((status["last"]["reason"], status["budget_left_today"]), ("budget_exhausted", 0))
        sent = vision.check.call_count
        self.tick(61, desk=True)
        with patch("backend.parentsense.activity.service.desk_crop") as crop:
            self.assertEqual(self.client.post("/api/checks/now").status_code, 202)
            self.settle()
        crop.assert_not_called()
        self.assertEqual(vision.check.call_count, sent)
        again = self.client.get("/api/checks/current").json()["last"]
        self.assertEqual((again["label"], again["reason"], again["tier"]), ("UNCLEAR", "budget_exhausted", 1))

    def test_no_checks_outside_an_active_assignment(self) -> None:
        self.tick(3, desk=True)
        self.assertEqual(self.client.post("/api/checks/now").status_code, 409)
        self.start()
        self.tick(3, desk=True)
        self.client.post(f"/api/assignments/{test_ps_api.READ}/pause")
        paused = self.client.post("/api/checks/now")
        self.assertEqual((paused.status_code, paused.json()["detail"]), (409, "Checks run only while an assignment is running"))
        self.client.post(f"/api/assignments/{test_ps_api.READ}/finish")
        self.assertEqual(self.client.post("/api/checks/now").status_code, 409)
        self.assertFalse(self.sent.is_set())

    def test_no_checks_when_ai_images_is_off(self) -> None:
        self.start()
        self.tick(3, desk=True)
        self.ps.activity._scheduler._rules = lambda: default_rules(AgeProfile.lower_secondary).model_copy(  # pyright: ignore[reportPrivateUsage]
            update={"ai_images": False},
        )
        off = self.client.post("/api/checks/now")
        self.assertEqual((off.status_code, off.json()["detail"]), (409, "AI checks are off for this desk"))
        self.assertFalse(self.sent.is_set())

    def test_nobody_at_the_desk(self) -> None:
        self.start()
        self.tick(3)  # no desk telemetry: nobody is seen
        refused = self.client.post("/api/checks/now")
        self.assertEqual((refused.status_code, refused.json()["detail"]), (409, "Nobody is at the desk"))

    def test_status_when_idle(self) -> None:
        status = self.client.get("/api/checks/current").json()
        self.assertEqual(
            status, {"check_id": None, "state": "idle", "trigger": None, "opened_at": None, "by_guardian": False,
                     "last": None, "ai_images": True, "budget_left_today": None},
        )

    def test_chair_vacant_with_camera_person_exposes_gate_reason_and_blocks_checks(self) -> None:
        self.start()
        self.ps.activity._scheduler._rules = lambda: default_rules(AgeProfile.lower_secondary).model_copy(  # pyright: ignore[reportPrivateUsage]
            update={"spot_checks": SpotChecks.frequent},
        )
        chair_snap = {"status": "connected", "last_fact": {"occupied": False}}
        with patch.object(self.runtime.chair, "snapshot", return_value=chair_snap):
            for _ in range(25):
                self.now += 1
                for source, payload in observed_desk(occupied=0).items():
                    self.runtime.engine.step(self.now, {source: payload})
                self.client.portal.call(self.runtime.tick)

            assignments = self.client.get("/api/assignments").json()
            active = next(a for a in assignments if a["assignment_id"] == test_ps_api.READ)
            self.assertEqual(active["current"]["gate_reason"], "Chair says nobody is sitting")

            refused = self.client.post("/api/checks/now")
            self.assertEqual((refused.status_code, refused.json()["detail"]), (409, "Chair says nobody is sitting"))
            self.assertFalse(self.sent.is_set())
            self.assertIsNone(self.ps.activity.open_check_id())


    def test_gate_says_the_chair_message_whatever_the_chair_link_status(self) -> None:
        for status in ("connected", "connecting", "unreachable", "disabled"):
            with self.subTest(status=status):
                state = ps_state(
                    sensors={"occupied": 0, "person_detected": True, "posture": "GOOD", "vision_available": True},
                    chair={"status": status, "last_fact": None},
                )
                self.assertEqual(ActivityService.gate(state), (False, "Chair says nobody is sitting"))

    def test_gate_without_a_camera_person_keeps_the_desk_message(self) -> None:
        state = ps_state(sensors={"occupied": 0, "person_detected": False, "posture": "NO_PERSON", "vision_available": True})
        self.assertEqual(ActivityService.gate(state), (False, "Nobody is at the desk"))


class RuntimeChecks(test_ps_runtime.RuntimeCase):
    def occupied_desk(self, luma: float | None):
        """A runtime whose chair is occupied and whose camera frame has the given brightness."""

        def state():
            base = dict(self.engine.state(self.wall))
            base["sensors"] = {
                **base["sensors"], "occupied": 1, "person_detected": True, "posture": "GOOD",
                "vision_available": True,
            }
            base["chair"] = {"status": "connected", "last_fact": {"occupied": True}}
            return base

        desk = None if luma is None else (lambda: desk_frame(luma))
        ps = self.runtime(None, state=state, desk=desk, rng=random.Random(1))
        ps.store.upsert(test_ps_lifecycle.make())
        ps.manager.start("a1", test_ps_runtime.utc(self.wall))
        return ps

    async def feed(self, ps, seconds: int = 4) -> dict:
        for _ in range(seconds):
            self.wall += 1
            await ps.tick(test_ps_runtime.utc(self.wall))
        ledger = ps.manager.ledger("a1")
        assert ledger is not None
        return {reason.value: n for reason, n in ledger.totals().unverified_by_reason.items() if n}

    async def test_camera_dark(self) -> None:
        reasons = await self.feed(self.occupied_desk(10.0))
        self.assertEqual(reasons, {"camera_dark": 4})

    async def test_a_bright_frame_is_not_dark(self) -> None:
        self.assertEqual(await self.feed(self.occupied_desk(120.0)), {"no_check": 4})

    async def test_no_frame_is_not_dark(self) -> None:
        self.assertNotIn("camera_dark", await self.feed(self.occupied_desk(None)))

    async def test_no_scheduled_check_opens_without_the_cloud(self) -> None:
        ps = self.occupied_desk(120.0)
        await self.feed(ps, 3)
        self.assertIsNone(ps.current_check().check_id)
        for _ in range(600):
            self.wall += 1
            await ps.tick(test_ps_runtime.utc(self.wall))
        self.assertIsNone(ps.activity.status().last)

    async def test_an_alert_is_emitted_under_the_engine_lock(self) -> None:
        ps = self.occupied_desk(120.0)
        owned: list[bool] = []

        class Probe:
            def handle(_, event: object) -> None:  # noqa: N805
                owned.append(self.engine.lock._is_owned())  # type: ignore[attr-defined]  # pyright: ignore

        self.engine.add_sink(Probe())
        ps._enforcement_alert("Head up, back to work.", test_ps_runtime.utc(self.wall))  # pyright: ignore[reportPrivateUsage]
        self.assertEqual(owned, [True])

    async def test_an_alert_is_a_stored_warning_that_beeps_with_the_enforcement_pattern(self) -> None:
        ps = self.occupied_desk(120.0)
        ps._enforcement_alert("Phone away, back to the worksheet.", test_ps_runtime.utc(self.wall))
        stored = [e for e in self.engine.store.events(limit=10) if e["event_type"] == "ENFORCEMENT_ALERT"]
        self.assertEqual(len(stored), 1)
        self.assertEqual(
            (stored[0]["severity"], stored[0]["beep"], stored[0]["beep_pattern"]), ("warning", True, "enforcement"),
        )

    async def test_fresh_verdict_sets_live_status_on_task_and_expires_after_120s(self) -> None:
        ps = self.occupied_desk(120.0)
        await self.feed(ps, 3)
        ps.activity._router.on_verdict(  # pyright: ignore[reportPrivateUsage]
            verdict(ActivityLabel.WRITING, test_ps_runtime.utc(self.wall)),
            test_ps_runtime.utc(self.wall),
        )
        await self.feed(ps, 5)
        assignment = ps.store.get("a1")
        assert assignment is not None
        view = ps.assignment_view(assignment)
        assert view.current is not None
        self.assertEqual(view.current.category, LedgerCategory.on_task)
        self.assertIsNone(view.current.reason)

        await self.feed(ps, 120)
        expired = ps.assignment_view(assignment)
        assert expired.current is not None
        self.assertEqual(expired.current.category, LedgerCategory.unverified)
        self.assertEqual(expired.current.reason, UnverifiedReason.no_check)


class EnforcementTests(unittest.TestCase):
    """The policy alone: pairs of tier-3 verdicts, a clock the tests move."""

    T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)

    def setUp(self) -> None:
        self.rules = default_rules(AgeProfile.lower_secondary)
        self.active = True
        self.alerts: list[tuple[str, datetime]] = []
        self.policy = EnforcementPolicy(
            rules=lambda: self.rules, active=lambda: self.active, emit=lambda m, n: self.alerts.append((m, n)),
        )

    def see(self, second: float, label: ActivityLabel = ActivityLabel.PHONE_IN_USE, *, tier: int = 3,
            confidence: float = 0.9) -> bool:
        at = self.T0 + timedelta(seconds=second)
        v = Verdict(
            check_id=f"c{second}", label=label, confidence=confidence, tier=tier,  # type: ignore[arg-type]
            trigger=CheckTrigger.T4, captured_at=at,
            reason=UnverifiedReason.unclear if label is ActivityLabel.UNCLEAR else None,
        )
        return self.policy.observe(v, at)

    def test_single_verdict_no_alert(self) -> None:
        self.assertFalse(self.see(0))
        self.assertEqual(self.alerts, [])

    def test_pair_too_close(self) -> None:
        self.see(0)
        self.assertFalse(self.see(15))
        self.assertEqual(self.alerts, [])

    def test_pair_in_range_alerts(self) -> None:
        self.see(0)
        self.assertTrue(self.see(25))
        self.assertEqual([m for m, _ in self.alerts], ["Phone away, back to the worksheet."])

    def test_a_pair_too_far_apart_is_a_new_first(self) -> None:
        self.see(0)
        self.assertFalse(self.see(130))
        self.assertTrue(self.see(160))

    def test_head_down_has_its_own_message(self) -> None:
        self.see(0, ActivityLabel.HEAD_DOWN)
        self.assertTrue(self.see(25, ActivityLabel.HEAD_DOWN))
        self.assertEqual(self.alerts[0][0], "Head up, back to work.")

    def test_different_label_between(self) -> None:
        self.see(0)
        self.see(25, ActivityLabel.WRITING)
        self.assertFalse(self.see(50))
        self.assertEqual(self.alerts, [])

    def test_two_different_off_task_labels_do_not_pair(self) -> None:
        self.see(0, ActivityLabel.PHONE_IN_USE)
        self.assertFalse(self.see(25, ActivityLabel.HEAD_DOWN))

    def test_an_unclear_between_breaks_the_pair(self) -> None:
        self.see(0)
        self.see(20, ActivityLabel.UNCLEAR, confidence=0.0)
        self.assertFalse(self.see(40))

    def test_only_confident_tier_three_verdicts_count(self) -> None:
        self.see(0)
        self.assertFalse(self.see(25, confidence=0.79))
        self.see(50)
        self.assertFalse(self.see(75, tier=2))
        self.assertEqual(self.alerts, [])

    def test_cooldown(self) -> None:
        self.see(0)
        self.assertTrue(self.see(25))
        self.see(200)
        self.assertFalse(self.see(225))  # 200 s after the alert
        self.see(290)
        self.assertTrue(self.see(335))  # 310 s after the alert
        self.assertEqual(len(self.alerts), 2)

    def test_rule_off(self) -> None:
        self.rules = self.rules.model_copy(update={"enforcement_buzzer": False})
        self.see(0)
        self.assertFalse(self.see(25))
        self.assertEqual(self.alerts, [])

    def test_unknown_rules_never_alert(self) -> None:
        self.rules = None  # type: ignore[assignment]
        self.see(0)
        self.assertFalse(self.see(25))

    def test_only_while_the_assignment_is_active(self) -> None:
        self.active = False
        self.see(0)
        self.assertFalse(self.see(25))
        self.assertEqual(self.alerts, [])


if __name__ == "__main__":
    unittest.main()
