"""When checks open, and the tier-3 vision client (spec v3 sections 5.2 and 9.2)."""

import base64
import json
import random
import threading
import unittest
from datetime import UTC, datetime, timedelta

import httpx

from backend.parentsense.activity.client import VisionClient, vision_context
from backend.parentsense.activity.constants import T4_MAX_INTERVAL_SECONDS, VISION_TIMEOUT_SECONDS
from backend.parentsense.activity.scheduler import (
    CheckBusy,
    CheckRateLimited,
    CheckRequest,
    CheckScheduler,
    ChecksOff,
)
from backend.parentsense.cloud.device_client import AuthenticatedClient
from parentsense_contracts.activity import ActivityLabel, CheckTrigger
from parentsense_contracts.family import AgeProfile, FamilyRules, SpotChecks, default_rules
from parentsense_contracts.ledger import UnverifiedReason

START = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def rules(spot: SpotChecks = SpotChecks.normal, *, ai_images: bool = True) -> FamilyRules:
    return default_rules(AgeProfile.lower_secondary).model_copy(update={"spot_checks": spot, "ai_images": ai_images})


def scheduler(spot: SpotChecks = SpotChecks.normal, *, ai_images: bool = True, seed: int = 7) -> CheckScheduler:
    family = rules(spot, ai_images=ai_images)
    return CheckScheduler(rules=lambda: family, rng=random.Random(seed))


def run(sched: CheckScheduler, seconds: int, *, posture: str = "GOOD", gate: bool = True, active: bool = True):
    """One tick per second; every check closes at once. Returns (second, request) pairs."""
    opened: list[tuple[int, CheckRequest]] = []
    for second in range(seconds):
        request = sched.tick(START + timedelta(seconds=second), gate, posture, active)
        if request is not None:
            opened.append((second, request))
            sched.closed(request.check_id)
    return opened


class SchedulerTests(unittest.TestCase):
    def test_spot_checks_rate(self) -> None:
        for spot, low, high in ((SpotChecks.normal, 45, 70), (SpotChecks.frequent, 72, 105), (SpotChecks.off, 0, 0)):
            with self.subTest(spot=spot):
                opened = run(scheduler(spot), 3600)
                self.assertTrue(low <= len(opened) <= high, len(opened))
                self.assertTrue(all(r.trigger is CheckTrigger.T4 for _, r in opened))

    def test_spot_checks_have_no_minimum_gap(self) -> None:
        seconds = [s for s, _ in run(scheduler(SpotChecks.frequent), 7200)]
        gaps = [b - a for a, b in zip(seconds, seconds[1:])]
        self.assertLessEqual(min(gaps), 5)  # an exponential gap is often short

    def test_spot_checks_are_capped_at_110s_and_still_random(self) -> None:
        sched = scheduler(SpotChecks.normal, seed=11)
        draws = [sched._draw_t4(START) for _ in range(500)]  # pyright: ignore[reportPrivateUsage]
        waits = [(d - START).total_seconds() for d in draws if d is not None]
        self.assertEqual(len(waits), 500)
        self.assertLessEqual(max(waits), T4_MAX_INTERVAL_SECONDS)
        self.assertLessEqual(min(waits), 5.0)
        self.assertGreater(len(set(round(w, 2) for w in waits)), 50)

        seconds = [s for s, _ in run(scheduler(SpotChecks.normal, seed=11), 7200)]
        gaps = [b - a for a, b in zip(seconds, seconds[1:])]
        self.assertLessEqual(max(gaps), int(T4_MAX_INTERVAL_SECONDS))
        self.assertGreater(len(set(gaps)), 5)

    def test_first_t4_check_opens_5_to_15s_after_gate_opens(self) -> None:
        for seed in range(1, 10):
            with self.subTest(seed=seed):
                opened = run(scheduler(SpotChecks.normal, seed=seed), 20)
                self.assertTrue(opened)
                first_s, first_req = opened[0]
                self.assertIs(first_req.trigger, CheckTrigger.T4)
                self.assertTrue(5 <= first_s <= 15, first_s)

        sched = scheduler(SpotChecks.normal, seed=7)
        for s in range(30):  # gate starts closed for 30 s
            self.assertIsNone(sched.tick(START + timedelta(seconds=s), False, "GOOD", True))
        after_open: list[tuple[int, CheckRequest]] = []
        for s in range(30, 50):
            req = sched.tick(START + timedelta(seconds=s), True, "GOOD", True)
            if req is not None:
                after_open.append((s - 30, req))
                sched.closed(req.check_id)
        self.assertTrue(after_open)
        self.assertIs(after_open[0][1].trigger, CheckTrigger.T4)
        self.assertTrue(5 <= after_open[0][0] <= 15, after_open[0][0])

        self.assertEqual(run(scheduler(SpotChecks.off, seed=7), 60), [])

    def test_t1_lean(self) -> None:
        self.assertEqual(run(scheduler(SpotChecks.off), 8, posture="LEAN_FORWARD"), [])  # 7 s of lean so far
        opened = run(scheduler(SpotChecks.off), 9, posture="LEAN_FORWARD")
        self.assertEqual([(s, r.trigger) for s, r in opened], [(8, CheckTrigger.T1)])

    def test_t1_cooldown(self) -> None:
        sched = scheduler(SpotChecks.off)
        opened = run(sched, 40, posture="LEAN_FORWARD")
        seconds = [s for s, _ in opened]
        self.assertEqual(seconds[0], 8)
        self.assertEqual(seconds[1] - seconds[0], 30)  # a second 8 s lean inside the cooldown does not open one
        self.assertTrue(all(r.trigger is CheckTrigger.T1 for _, r in opened))

    def test_a_phone_hint_opens_a_check_at_most_once_per_cooldown(self) -> None:
        sched = scheduler(SpotChecks.off)
        opened: list[int] = []
        for second in range(300):
            request = sched.tick(START + timedelta(seconds=second), True, "GOOD", True, phone_hint=True)
            if request is not None:
                self.assertIs(request.trigger, CheckTrigger.T1)
                opened.append(second)
                sched.closed(request.check_id)
        self.assertEqual(opened, [0, 120, 240])

    def test_a_phone_hint_needs_the_gates_and_images(self) -> None:
        for name, kwargs, sched in (
            ("gate closed", {"gate": False}, scheduler(SpotChecks.off)),
            ("not active", {"active": False}, scheduler(SpotChecks.off)),
            ("ai_images off", {}, scheduler(SpotChecks.off, ai_images=False)),
        ):
            with self.subTest(name):
                gate, active = kwargs.get("gate", True), kwargs.get("active", True)
                self.assertIsNone(sched.tick(START, gate, "GOOD", active, phone_hint=True))

    def test_a_pending_confirmation_goes_before_a_hint(self) -> None:
        sched = scheduler(SpotChecks.off)
        sched.schedule_confirmation(START - timedelta(seconds=60))
        request = sched.tick(START, True, "GOOD", True, phone_hint=True)
        assert request is not None
        self.assertIs(request.trigger, CheckTrigger.T6)

    def test_other_postures_never_open_t1(self) -> None:
        for posture in ("GOOD", "SLOUCH", "LEAN_LEFT_RIGHT", "UNKNOWN"):
            with self.subTest(posture=posture):
                self.assertEqual(run(scheduler(SpotChecks.off), 120, posture=posture), [])

    def test_gates(self) -> None:
        self.assertEqual(run(scheduler(SpotChecks.frequent), 3600, gate=False), [])
        self.assertEqual(run(scheduler(SpotChecks.frequent), 3600, active=False), [])
        self.assertEqual(run(scheduler(SpotChecks.off), 60, posture="LEAN_FORWARD", gate=False), [])

    def test_a_closed_gate_drops_the_timers(self) -> None:
        sched = scheduler(SpotChecks.off)
        run(sched, 6, posture="LEAN_FORWARD")
        sched.tick(START + timedelta(seconds=6), False, "LEAN_FORWARD", True)  # the student stepped away
        self.assertEqual(run(sched, 7, posture="LEAN_FORWARD"), [])

    def test_only_one_check_is_open(self) -> None:
        sched = scheduler(SpotChecks.frequent)
        first = None
        for second in range(3600):
            request = sched.tick(START + timedelta(seconds=second), True, "LEAN_FORWARD", True)
            if first is None:
                first = request
            elif request is not None:
                self.fail("a second check opened while the first was open")
        self.assertIsNotNone(first)
        self.assertEqual(sched.open_check, first.check_id if first else None)

    def test_t5_limits(self) -> None:
        sched = scheduler()
        first = sched.request_now(START)
        self.assertIs(first.trigger, CheckTrigger.T5)
        with self.assertRaises(CheckBusy):
            sched.request_now(START + timedelta(seconds=5))
        sched.closed(first.check_id)
        with self.assertRaises(CheckRateLimited):
            sched.request_now(START + timedelta(seconds=30))
        guardian = sched.request_now(START + timedelta(seconds=30), cmd_id="cmd-1")  # a Peek skips the student limit
        self.assertEqual(guardian.cmd_id, "cmd-1")
        sched.closed(guardian.check_id)
        again = sched.request_now(START + timedelta(seconds=61))
        self.assertIs(again.trigger, CheckTrigger.T5)

    def test_confirmation_opens_20_to_30_seconds_later(self) -> None:
        sched = scheduler(SpotChecks.off)
        sched.schedule_confirmation(START)
        opened = run(sched, 60)
        self.assertEqual(len(opened), 1)
        second, request = opened[0]
        self.assertIs(request.trigger, CheckTrigger.T6)
        self.assertTrue(20 <= second <= 30, second)

    def test_no_checks_when_ai_images_is_off(self) -> None:
        sched = scheduler(SpotChecks.frequent, ai_images=False)
        sched.schedule_confirmation(START)
        self.assertEqual(run(sched, 3600, posture="LEAN_FORWARD"), [])
        with self.assertRaises(ChecksOff):
            sched.request_now(START)
        with self.assertRaises(ChecksOff):
            sched.request_now(START, cmd_id="cmd-1")  # a guardian cannot override the family rule

    def test_an_unpaired_desk_uses_the_default_rules(self) -> None:
        sched = CheckScheduler(rules=lambda: None, rng=random.Random(1))
        self.assertGreater(len(run(sched, 3600)), 0)


CHECK_ID = "c-0123456789ab"
THING = "desk001"
CROP = b"\xff\xd8 never-a-real-jpeg \xff\xd9"
REQUEST = CheckRequest(CHECK_ID, CheckTrigger.T4, START)
SENSORS = {
    "posture": "LEAN_FORWARD", "occupied": 1, "accel_dyn_g": 0.04, "noise_dbfs": -34.2, "temperature_c": 29.8,
}


def answer(**changes: object) -> dict[str, object]:
    return {
        "activity": "WRITING", "confidence": 0.86, "material": "math worksheet",
        "evidence": "Pencil on a printed worksheet.", "model": "test-model", "latency_ms": 900, **changes,
    }


class ClientTests(unittest.TestCase):
    def client(self, handler, *, timeout_s: float = VISION_TIMEOUT_SECONDS) -> VisionClient:
        api = AuthenticatedClient(
            base_url="https://device.example.test", token="", prefix="",
            httpx_args={"transport": httpx.MockTransport(handler)},
        )
        return VisionClient(api, THING, timeout_s=timeout_s)

    def check(self, client: VisionClient, **kwargs: object):
        context = vision_context(SENSORS)  # type: ignore[arg-type]
        return client.check(CROP, REQUEST, context, "a-0142", **kwargs)  # type: ignore[arg-type]

    def test_a_confident_answer_is_a_tier_3_verdict(self) -> None:
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json=answer())

        verdict = self.check(self.client(handler), captured_at=START + timedelta(seconds=2))
        self.assertEqual((verdict.label, verdict.tier, verdict.confidence), (ActivityLabel.WRITING, 3, 0.86))
        self.assertEqual((verdict.check_id, verdict.trigger, verdict.material), (CHECK_ID, CheckTrigger.T4, "math worksheet"))
        self.assertEqual(verdict.captured_at, START + timedelta(seconds=2))
        self.assertIsNone(verdict.reason)
        request = seen[0]
        self.assertEqual(request.url.path, f"/v1/devices/{THING}/vision-check")
        body = json.loads(request.content)
        self.assertEqual(base64.b64decode(body["image_jpeg_b64"]), CROP)
        self.assertEqual((body["check_id"], body["trigger"], body["assignment_id"]), (CHECK_ID, "T4", "a-0142"))
        self.assertEqual(body["context"], {
            "posture": "LEAN_FORWARD", "occupied": 1, "accel_dyn_g": 0.04, "noise_dbfs": -34.2, "temperature_c": 29.8,
        })

    def test_the_context_omits_readings_the_desk_does_not_have(self) -> None:
        sensors = {**SENSORS, "occupied": None, "accel_dyn_g": None, "noise_dbfs": None}
        body = vision_context(sensors).to_dict()  # type: ignore[arg-type]
        self.assertNotIn("occupied", body)
        self.assertIsNone(body["noise_dbfs"])  # an unknown reading is null, never 0

    def test_client_maps_errors(self) -> None:
        for status, reason in ((429, UnverifiedReason.budget_exhausted), (403, UnverifiedReason.ai_unavailable),
                               (500, UnverifiedReason.ai_unavailable), (502, UnverifiedReason.ai_unavailable)):
            with self.subTest(status=status):
                verdict = self.check(self.client(lambda request, status=status: httpx.Response(status)))
                self.assertEqual((verdict.label, verdict.reason, verdict.confidence), (ActivityLabel.UNCLEAR, reason, 0.0))

    def test_a_timeout_is_ai_unavailable(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("slow", request=request)

        client = self.client(handler)
        verdict = self.check(client)
        self.assertEqual((verdict.label, verdict.reason), (ActivityLabel.UNCLEAR, UnverifiedReason.ai_unavailable))
        self.assertEqual(VISION_TIMEOUT_SECONDS, 15.0)
        self.assertEqual(client._api.get_httpx_client().timeout, httpx.Timeout(15.0))  # pyright: ignore[reportPrivateUsage]

    def test_the_whole_call_is_bounded(self) -> None:
        release = threading.Event()
        self.addCleanup(release.set)

        def handler(request: httpx.Request) -> httpx.Response:
            release.wait(5)  # a server that drips or hangs; the edge must not
            return httpx.Response(200, json=answer())

        client = self.client(handler, timeout_s=0.3)
        verdict = self.check(client)
        self.assertEqual((verdict.label, verdict.reason), (ActivityLabel.UNCLEAR, UnverifiedReason.ai_unavailable))

    def test_a_network_failure_is_ai_unavailable(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("no route", request=request)

        verdict = self.check(self.client(handler))
        self.assertEqual(verdict.reason, UnverifiedReason.ai_unavailable)

    def test_low_confidence_is_unclear(self) -> None:
        verdict = self.check(self.client(lambda request: httpx.Response(200, json=answer(confidence=0.6))))
        self.assertEqual((verdict.label, verdict.reason, verdict.confidence), (ActivityLabel.UNCLEAR, UnverifiedReason.unclear, 0.6))

    def test_the_model_abstaining_is_unclear(self) -> None:
        verdict = self.check(self.client(lambda request: httpx.Response(200, json=answer(activity="UNCLEAR", confidence=0.0))))
        self.assertEqual((verdict.label, verdict.reason), (ActivityLabel.UNCLEAR, UnverifiedReason.unclear))

    def test_an_answer_outside_the_contract_is_ai_unavailable(self) -> None:
        verdict = self.check(self.client(lambda request: httpx.Response(200, json={"activity": "SLEEPING"})))
        self.assertEqual(verdict.reason, UnverifiedReason.ai_unavailable)

    def test_evidence_is_clipped_to_the_contract(self) -> None:
        verdict = self.check(self.client(lambda request: httpx.Response(200, json=answer(evidence="e" * 500))))
        self.assertEqual(len(verdict.evidence or ""), 200)

    def test_a_guardians_peek_keeps_its_cmd_id(self) -> None:
        peek = CheckRequest(CHECK_ID, CheckTrigger.T5, START, cmd_id="cmd-9")
        verdict = self.client(lambda request: httpx.Response(200, json=answer())).check(
            CROP, peek, vision_context(SENSORS), "a-0142",  # type: ignore[arg-type]
        )
        self.assertEqual((verdict.trigger, verdict.cmd_id), (CheckTrigger.T5, "cmd-9"))

    def test_crop_bytes_never_reach_logs_or_errors(self) -> None:
        marker = base64.b64encode(CROP).decode("ascii")

        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError(f"failed sending {request.content[:40]!r}", request=request)

        with self.assertLogs(level="DEBUG") as logs:
            verdict = self.check(self.client(handler))
        text = "\n".join(logs.output)
        self.assertNotIn(marker, text)
        self.assertNotIn("never-a-real-jpeg", text)
        self.assertNotIn("image_jpeg_b64", text)
        self.assertNotIn(marker, repr(verdict))
        self.assertIn(CHECK_ID, text)


if __name__ == "__main__":
    unittest.main()
