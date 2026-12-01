from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

from base import CloudTestCase
from parentsense_cloud.common.ddb import AssignmentRow, attempt_key
from parentsense_cloud.ingest.handler import handler
from parentsense_cloud.ingest.influx import line_for
from parentsense_cloud.ingest.rules import Rejection, accept
from parentsense_contracts.mqtt import EnvironmentMessage


class IngestTests(CloudTestCase):
    def setUp(self):
        super().setUp()
        self.seed_paired_desk()
        self.start = datetime(2026, 12, 1, 17, tzinfo=UTC)
        self.assignment = AssignmentRow.model_validate({
            "assignment_id": "a1", "household_id": "h1", "thing_id": self.thing,
            "student_id": "s1", "created_by": "guardian:guardian", "kind": "homework",
            "title": "Math", "subject": "math", "work_type": "paper",
            "start_after": self.start, "due_by": self.start + timedelta(minutes=45),
            "expected_minutes": 30, "handin_methods": ["photo"], "handin_default": "photo",
            "allow_late": True,
        }, strict=False)
        self.tables.assignments.put(self.assignment, self.thing, "a1")

    def event(self, topic, minutes, **fields):
        return {
            "topic_name": topic,
            "event_id": str(uuid4()),
            "thing_id": self.thing,
            "ts": (self.start + timedelta(minutes=minutes)).isoformat(),
            "source": "hardware",
            "clock_synced": True,
            "assignment_id": "a1",
            "attempt": 1,
            **fields,
        }

    def activity(self):
        return self.event("activity", 5, verdict={
            "check_id": "check1", "label": "WRITING", "confidence": 0.9,
            "tier": 1, "trigger": "T4", "captured_at": self.start.isoformat(),
        })

    def summary(self, minutes, state):
        return {
            "assignment_id": "a1", "attempt": 1, "started_at": self.start.isoformat(),
            "ended_at": (self.start + timedelta(minutes=minutes)).isoformat(),
            "end_state": state, "phone_parked_seconds": 0, "handin_id": None,
            "conditions": {
                "temperature_c_avg": None, "humidity_percent_avg": None,
                "noise_dbfs_avg": None, "posture_good_ratio": None,
                "motion_episodes": None, "posture_warnings": 0,
            },
            "totals": {"seconds": dict.fromkeys(
                ("on_task", "screen", "off_task", "break", "unverified", "paused", "offline"), 0,
            ), "unverified_by_reason": {}},
            "clock_unsynced": False, "lock_violations": 0,
        }

    def test_duplicate_applied_once(self):
        event = self.activity()
        handler(event, None)
        with self.assertLogs("parentsense_cloud.ingest", level="INFO") as logs:
            handler(event, None)
        self.assertIn("duplicate", "\n".join(logs.output))
        self.assertEqual(len(self.tables.timeline.query("a1#1")), 1)

    def assignment_event(self, minutes, state, summary=None):
        return self.event(
            "assignment", minutes, state=state, at=(self.start + timedelta(minutes=minutes)).isoformat(),
            totals=None, summary=summary, handin_id=None,
        )

    def test_out_of_order_replay(self):
        handler(self.assignment_event(50, "FINISHED"), None)
        handler(self.assignment_event(5, "ACTIVE"), None)
        row = self.tables.assignments.get(self.thing, "a1")
        self.assertEqual(row.state, "FINISHED")
        self.assertEqual(row.event_ts, self.start + timedelta(minutes=50))
        self.assertEqual(len(self.tables.timeline.query("a1#1")), 2)

    def test_new_summary_replaces_same_attempt_despite_replay(self):
        earlier = self.assignment_event(45, "OVERDUE", self.summary(45, "OVERDUE"))
        later = self.assignment_event(51, "SUBMITTED", self.summary(51, "SUBMITTED"))
        for event in (earlier, later, earlier, later, earlier | {"event_id": str(uuid4())}):
            handler(event, None)
        window = self.tables.windows.get("a1", attempt_key(1))
        self.assertEqual(window.end_state, "SUBMITTED")
        self.assertEqual(len(self.tables.windows.query("a1")), 1)

    def test_summary_and_late_activity_regenerate_report(self):
        summary = self.assignment_event(45, "SUBMITTED", self.summary(45, "SUBMITTED"))
        with patch("parentsense_cloud.ingest.handler.invoke_report") as invoke:
            handler(summary, None)
            handler(self.activity(), None)
        self.assertEqual(invoke.call_count, 2)
        self.assertEqual(invoke.call_args.args[1:], ("a1", 1))

    def test_report_queue_failure_does_not_block_ingest(self):
        event = self.assignment_event(45, "SUBMITTED", self.summary(45, "SUBMITTED"))
        with patch.dict("os.environ", {"REPORT_LAMBDA_NAME": "ps-test-report"}), \
                patch("parentsense_cloud.report.invoke._client") as client:
            client.return_value.invoke.side_effect = OSError("unavailable")
            handler(event, None)
            handler(self.activity(), None)
        self.assertEqual(client.return_value.invoke.call_count, 2)
        self.assertIsNotNone(self.tables.ingest_dedupe.get(event["event_id"]))
        self.assertIsNotNone(self.tables.windows.get("a1", attempt_key(1)))

    def environment(self, minutes, **fields):
        event = self.event(
            "environment", minutes, temperature_c=None, humidity_percent=65.0, noise_dbfs=None,
        ) | fields
        event.pop("topic_name")
        return EnvironmentMessage.model_validate(event, strict=False)

    def test_window_rule(self):
        def check(minutes):
            return accept(self.environment(minutes), device=self.device, assignment=self.assignment, stage="prod")
        self.assertEqual(check(-11), Rejection.outside_window)
        self.assertIsNone(check(-9))
        self.assertIsNone(check(45 + 23 * 60))
        self.assertEqual(check(45 + 25 * 60), Rejection.outside_window)

    def test_simulator_rejected_in_prod_but_accepted_in_dev(self):
        event = self.activity() | {"source": "simulator"}
        handler(event, None)
        self.assertEqual(self.tables.timeline.query("a1#1"), [])
        with patch.dict("os.environ", {"STAGE": "dev"}):
            handler(event, None)
        self.assertEqual(len(self.tables.timeline.query("a1#1")), 1)

    def test_self_time_rejected(self):
        msg = self.environment(0, assignment_id=None, attempt=None)
        self.assertEqual(accept(msg, device=self.device, assignment=None, stage="prod"), Rejection.self_time)

    def test_none_not_written(self):
        line = line_for("environment", self.environment(0))
        self.assertNotIn("temperature_c", line)
        self.assertIn("humidity_percent=65.0", line)

    def test_malformed_messages_log_only_metadata(self):
        event = self.activity() | {"image_jpeg_b64": "private-camera-bytes"}
        with self.assertLogs("parentsense_cloud.ingest", level="INFO") as logs:
            handler(event, None)
        self.assertNotIn("private-camera-bytes", "\n".join(logs.output))
        self.assertEqual(self.tables.timeline.query("a1#1"), [])

    def test_live_readings_survive_failed_influx_write_and_late_replay(self):
        earlier = self.event("environment", 1, temperature_c=25.0, humidity_percent=None, noise_dbfs=None)
        later = self.event("environment", 2, temperature_c=30.0, humidity_percent=None, noise_dbfs=None)
        with patch("parentsense_cloud.ingest.handler.write_line", side_effect=OSError("private body")):
            with self.assertLogs("parentsense_cloud.ingest", level="WARN"):
                with self.assertRaisesRegex(RuntimeError, r"^Ingest failed \(OSError\)$"):
                    handler(earlier, None)
        self.assertIsNone(self.tables.ingest_dedupe.get(earlier["event_id"]))
        with patch("parentsense_cloud.ingest.handler.write_line") as write:
            handler(later, None)
            handler(earlier, None)
            handler(earlier, None)
        self.assertEqual(write.call_count, 2)
        self.assertEqual(self.tables.devices.get(self.thing).live.environment.temperature_c, 30.0)

    def test_health_and_ack_keep_the_latest_event(self):
        from parentsense_cloud.common.ddb import CommandRow
        self.tables.commands.put(CommandRow(
            cmd_id="cmd1", thing_id=self.thing, kind="capture_now", status="sent",
            issued_at=self.start, expires_at=int(self.start.timestamp()) + 30,
            check_id=None, verdict=None,
        ), "cmd1")

        for minute, status in ((2, "done"), (1, "expired")):
            at = self.start + timedelta(minutes=minute)
            handler(self.event(
                "health", minute, assignment_id=None, attempt=None, online=True,
                pi_temperature_c=None, versions={}, outbox_depth=0, locked=False, chair_link="online",
            ), None)
            handler({
                "topic_name": "cmd/ack", "thing_id": self.thing, "cmd_id": "cmd1",
                "status": status, "check_id": None, "at": at.isoformat(),
            }, None)
        self.assertEqual(self.tables.devices.get(self.thing).last_seen, self.start + timedelta(minutes=2))
        self.assertEqual(self.tables.commands.get("cmd1").status, "done")
