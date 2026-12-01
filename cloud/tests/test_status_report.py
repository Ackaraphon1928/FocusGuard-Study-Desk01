from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from base import CloudTestCase
from parentsense_cloud.common.ddb import AssignmentRow, HandinRow, WindowRow, attempt_key
from parentsense_cloud.portal.views import Narrative, TimelineItem
from parentsense_contracts.assignment import AssignmentState
from parentsense_contracts.handin import HandinVerdict


class StatusReportTests(CloudTestCase):
    def setUp(self):
        super().setUp()
        self.seed_paired_desk()
        self.now = datetime.now(UTC)
        self.assignment = AssignmentRow.model_validate({
            "assignment_id": "a1", "household_id": "h1", "thing_id": self.thing,
            "student_id": "s1", "created_by": "guardian:guardian", "kind": "homework",
            "title": "Math", "subject": "math", "work_type": "paper",
            "start_after": self.now - timedelta(hours=2), "due_by": self.now + timedelta(minutes=30),
            "expected_minutes": 30, "handin_methods": ["photo"], "handin_default": "photo",
            "allow_late": True,
        }, strict=False)

    def status(self):
        response = self.portal.get(f"/v1/devices/{self.thing}/status", headers=self.guardian)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def save_health_age(self, seconds):
        device = self.device.model_copy(update={"last_seen": self.now - timedelta(seconds=seconds)})
        self.tables.devices.put(device, self.thing)

    def test_online_uses_last_health(self):
        self.save_health_age(60)
        self.assertTrue(self.status()["online"])
        self.save_health_age(-5)
        self.assertTrue(self.status()["online"])
        self.save_health_age(-600)
        self.assertFalse(self.status()["online"])
        self.save_health_age(200)
        self.assertFalse(self.status()["online"])

    def test_offline_overdue_is_provisional(self):
        row = self.assignment.model_copy(update={"due_by": self.now - timedelta(minutes=5)})
        self.tables.assignments.put(row, self.thing, "a1")
        self.save_health_age(200)
        current = self.status()["current"]
        self.assertEqual(current["state"], "OVERDUE")
        self.assertTrue(current["provisional"])
        self.assertEqual(self.tables.assignments.get(self.thing, "a1").state, "SCHEDULED")

    def test_current_shows_running_ledger_and_label(self):
        self.save_health_age(60)
        window = self.window(1)
        row = self.assignment.model_copy(update={
            "state": AssignmentState.PAUSED, "totals": window.totals, "started_at": window.started_at,
        })
        self.tables.assignments.put(row, self.thing, "a1")
        self.tables.timeline.put(TimelineItem.model_validate({
            "ts": self.now, "kind": "verdict", "text": "Writing",
            "verdict": {
                "check_id": "c1", "label": "WRITING", "confidence": 0.9, "tier": 1,
                "trigger": "T4", "captured_at": self.now,
            },
        }, strict=False), "a1#1", "latest-review")
        current = self.status()["current"]
        self.assertEqual(current["state"], "PAUSED")
        self.assertEqual(current["totals"]["seconds"]["on_task"], 60)
        self.assertEqual(current["current_label"], "WRITING")

    def window(self, attempt):
        return WindowRow.model_validate({
            "assignment_id": "a1", "attempt": attempt, "started_at": self.now - timedelta(minutes=5),
            "ended_at": self.now, "end_state": "SUBMITTED", "phone_parked_seconds": 0,
            "handin_id": f"handin-{attempt}", "clock_unsynced": False, "lock_violations": 0,
            "conditions": {
                "temperature_c_avg": None, "humidity_percent_avg": None,
                "noise_dbfs_avg": None, "posture_good_ratio": None,
                "motion_episodes": None, "posture_warnings": 0,
            },
            "totals": {"seconds": dict.fromkeys(
                ("on_task", "screen", "off_task", "break", "unverified", "paused", "offline"), 60,
            ), "unverified_by_reason": {}},
        }, strict=False)

    def test_report_returns_all_windows_and_latest_attempt_details(self):
        row = self.assignment.model_copy(update={"redo_count": 1, "state": AssignmentState.SUBMITTED})
        self.tables.assignments.put(row, self.thing, "a1")
        for attempt in (2, 1):
            self.tables.windows.put(self.window(attempt), "a1", attempt_key(attempt))
            self.tables.timeline.put(TimelineItem(
                ts=self.now, kind="transition", state=AssignmentState.SUBMITTED, text=f"Attempt {attempt}",
            ), f"a1#{attempt}", "submitted")
        verdict = HandinVerdict.model_validate({
            "handin_id": "handin-2", "method": "photo", "completion": "COMPLETE",
            "matches_subject": "YES", "confidence": 0.8, "material": "Math",
            "evidence": None, "reuse_suspected": False, "late": False,
        }, strict=False)
        self.tables.handins.put(HandinRow(assignment_id="a1", verdict=verdict), "handin-2")
        self.tables.reports.put(Narrative(
            persona="supportive", text="Good work", source="template",
            cousin_line=None, footnote=None, generated_at=self.now,
        ), "a1", "2")
        response = self.portal.get("/v1/assignments/a1/report", headers=self.guardian)
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual([window["attempt"] for window in data["windows"]], [1, 2])
        self.assertEqual([item["text"] for item in data["timeline"]], ["Attempt 2"])
        self.assertEqual(data["handin"]["handin_id"], "handin-2")
        self.assertEqual(data["narrative"]["text"], "Good work")
        self.assertEqual(data["evidence"], [])
        outsider = self.portal.get("/v1/assignments/a1/report", headers={"X-Test-User": "outsider"})
        self.assertEqual(outsider.status_code, 404)

    @patch.dict("os.environ", {"REPORT_LAMBDA_NAME": "report"})
    @patch("parentsense_cloud.report.invoke.invoke_report")
    @patch("parentsense_cloud.report.invoke.datetime")
    def test_missing_report_is_retried_at_most_once_per_cooldown(self, clock, invoke):
        self.tables.assignments.put(self.assignment, self.thing, "a1")
        window = self.window(1).model_copy(update={"handin_id": None})
        self.tables.windows.put(window, "a1", attempt_key(1))

        def poll():
            response = self.portal.get("/v1/assignments/a1/report", headers=self.guardian)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertIsNone(response.json()["narrative"])

        clock.now.return_value = self.now + timedelta(seconds=29)
        poll()
        invoke.assert_not_called()

        clock.now.return_value = self.now + timedelta(seconds=30)
        poll()
        poll()
        invoke.assert_called_once()
        self.assertEqual(invoke.call_args.args[1:], ("a1", 1))

        clock.now.return_value = self.now + timedelta(seconds=60)
        poll()
        self.assertEqual(invoke.call_count, 2)
