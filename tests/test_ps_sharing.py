import tempfile
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import cast

from parentsense_contracts.assignment import AssignmentState
from parentsense_contracts.mqtt import ActivityMessage, HealthMessage

from backend.models import RuntimeState
from backend.parentsense.cloud.outbox import Outbox
from backend.parentsense.cloud.publishers import PublishContext, Publishers
from backend.parentsense.cloud.sharing import SharingFilter
from backend.parentsense.types import Transition

from test_ps_outbox import NOW


def snapshot() -> RuntimeState:
    return cast(RuntimeState, {
        "mode": "demo", "vision_source": "simulated",
        "sensors": {
            "occupied": 1, "temperature_c": 27.0, "humidity_percent": None, "noise_dbfs": -30.0,
            "posture": "GOOD", "confidence": 0.9, "fps": 20.0,
            "gyro_x": 99.0, "accel_x": 88.0, "landmarks": ["private"], "frame": "private",
        },
        "chair": {
            "status": "connected", "imu_available": True,
            "last_fact": {"occupied": True, "boot_id": "secret", "mac": "secret", "seq": 12},
            "samples": [42],
        },
        "vision_runtime": {"trackerState": "TRACKING", "frame": "secret"},
    })


class SharingTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.outbox = Outbox(Path(folder.name) / "outbox.sqlite")
        self.addCleanup(self.outbox.close)
        self.sharing = SharingFilter()
        self.publishers = Publishers(self.outbox, self.sharing, "desk001", "simulator")
        self.ctx = PublishContext("a1", 1, True, False, True, {}, False)

    def payloads(self, name: str) -> list[str]:
        self.publishers.flush()
        return [row.payload_json for row in self.outbox.peek(100) if row.topic.endswith(f"/{name}")]

    def test_environment_cadence_and_demo_source(self) -> None:
        state = snapshot()
        for second in range(60):
            self.publishers.on_tick(NOW + timedelta(seconds=second), state, self.ctx)
        self.assertEqual(self.outbox.depth(), 0)
        payloads = self.payloads("environment")
        self.assertEqual(len(payloads), 6)
        self.assertTrue(all('"source":"simulator"' in payload for payload in payloads))

    def test_idle_environment_cadence(self) -> None:
        state = snapshot()
        state["sensors"]["occupied"] = 0
        for second in range(65):
            self.publishers.on_tick(NOW + timedelta(seconds=second), state, self.ctx)
        self.assertEqual(len(self.payloads("environment")), 2)

    def test_posture_change_and_private_input_fields(self) -> None:
        state = snapshot()
        self.publishers.on_tick(NOW, state, self.ctx)
        state["sensors"]["posture"] = "SLOUCH"
        self.publishers.on_tick(NOW + timedelta(seconds=1), state, self.ctx)
        self.assertEqual(len(self.payloads("posture")), 2)
        for row in self.outbox.peek(100):
            for private in ("boot_id", "mac", "samples", "last_fact", "gyro_x", "accel_x", "frame", "landmarks"):
                self.assertNotIn(f'"{private}"', row.payload_json)
        health, = self.payloads("health")
        self.assertNotIn('"occupied"', health)
        self.assertEqual(HealthMessage.model_validate_json(health).chair_link, "connected")

    def test_no_assignment_telemetry_in_self_time_or_while_paused(self) -> None:
        self_time = replace(
            self.ctx, assignment_id=None, attempt=None, in_assignment=False,
            self_sharing={"environment": True, "posture": True},
        )
        self.publishers.on_tick(NOW, snapshot(), self_time)
        self.publishers.on_tick(NOW + timedelta(seconds=1), snapshot(), replace(self.ctx, paused=True))
        self.publishers.on_transition(
            Transition("a1", 1, AssignmentState.ACTIVE, AssignmentState.PAUSED, NOW, "student_pause")
        )
        self.publishers.flush()
        self.assertEqual([r.topic.rsplit("/", 1)[1] for r in self.outbox.peek(10)], ["health", "assignment"])

    def test_verdict_uses_capture_time_and_obeys_sharing_pause(self) -> None:
        from parentsense_contracts.activity import ActivityLabel, CheckTrigger, Verdict

        verdict = Verdict(
            check_id="check", label=ActivityLabel.READING, confidence=0.9, tier=1,
            trigger=CheckTrigger.T4, captured_at=NOW,
        )
        self.publishers.on_verdict(verdict, replace(self.ctx, sharing_paused=True))
        self.publishers.on_verdict(verdict, self.ctx)
        payload, = self.payloads("activity")
        activity = ActivityMessage.model_validate_json(payload)
        self.assertEqual(activity.ts, NOW)
        self.assertEqual(activity.verdict, verdict)
