import base64
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, unquote, urlsplit
from unittest.mock import Mock, patch

import boto3
import requests
from fastapi.testclient import TestClient

from base import CloudTestCase
from parentsense_cloud.common.ddb import AssignmentRow
from parentsense_cloud.device.app import create_device_app
from parentsense_cloud.handin.handler import handler
from parentsense_contracts.mqtt import HandinResultMessage

NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)
JPEG = b"\xff\xd8synthetic page\xff\xd9"


class HandinTests(CloudTestCase):
    def setUp(self):
        super().setUp()
        self.seed_paired_desk()
        self.assignment = AssignmentRow.model_validate({
            "assignment_id": "a1", "household_id": "h1", "thing_id": self.thing,
            "student_id": "s1", "created_by": "guardian", "title": "Fractions worksheet",
            "subject": "Math", "kind": "homework", "work_type": "paper",
            "start_after": NOW - timedelta(hours=2), "due_by": NOW + timedelta(hours=1),
            "expected_minutes": 30, "state": "HANDIN_PENDING", "allow_late": True,
            "handin_methods": ["photo", "mark_done"], "handin_default": "photo",
        }, strict=False)
        self.tables.assignments.put(self.assignment, self.thing, "a1")
        self.s3 = boto3.client("s3")
        self.s3.create_bucket(Bucket="school-media")
        self.enterContext(patch.dict("os.environ", {
            "MEDIA_BUCKET": "school-media", "GEMINI_PROJECT_ID": "test-project", "GEMINI_AWS_CREDENTIALS": "{}",
        }))
        self.iot_data = self.enterContext(patch("parentsense_cloud.handin.storage.iot_data", return_value=Mock()))
        self.session = Mock()
        self.enterContext(patch("parentsense_cloud.common.gemini._session", return_value=self.session))
        self.enterContext(patch("parentsense_cloud.device.routes_handin.now", return_value=NOW))
        self.device_api = self.enterContext(TestClient(create_device_app()))
        self.base = f"/v1/devices/{self.thing}/handins"

    def create(self, count=1, method="photo"):
        response = self.device_api.post(self.base, json={
            "assignment_id": "a1", "method": method,
            "files": [
                {"name": f"draft-{index + 1}.jpg", "content_type": "image/jpeg", "bytes": len(JPEG)}
                for index in range(count)
            ],
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def upload(self, registration, index):
        name = registration["uploads"][index]["name"]
        key = f"handins/h1/a1/{registration['handin_id']}/{name}"
        self.s3.put_object(Bucket="school-media", Key=key, Body=JPEG, ContentType="image/jpeg")
        return {"Records": [{"s3": {"bucket": {"name": "school-media"}, "object": {"key": key}}}]}

    def stub_answer(self, text):
        self.session.request.return_value.json.return_value = {"candidates": [{
            "finishReason": "STOP", "content": {"parts": [{"text": text}]},
        }]}

    def result(self):
        published = self.iot_data.return_value.publish.call_args.kwargs
        self.assertEqual(published["topic"], f"parentsense/v1/{self.thing}/handin/result")
        return HandinResultMessage.model_validate_json(published["payload"])

    def test_presign_limits(self):
        job = self.create(2)
        self.assertEqual(len(job["uploads"]), 2)
        self.assertEqual(job["handin_id"], self.create(2)["handin_id"])
        for upload in job["uploads"]:
            url = urlsplit(upload["put_url"])
            self.assertIn(f"handins/h1/a1/{job['handin_id']}/", unquote(url.path))
            self.assertIn("content-type", parse_qs(url.query)["X-Amz-SignedHeaders"][0].split(";"))
            self.assertEqual(upload["max_bytes"], 10_485_760)

    def test_mark_done_publishes_now_and_submit_replays_result(self):
        job = self.create(0, "mark_done")
        message = self.result()
        self.assertEqual(message.verdict.completion, "SELF_REPORTED")
        self.assertEqual(job["uploads"], [])
        response = self.device_api.post(f"{self.base}/{job['handin_id']}/submit")
        self.assertEqual(response.status_code, 202)
        self.assertEqual(self.result().event_id, message.event_id)
        from parentsense_cloud.handin.storage import attempt_handin
        self.assertEqual(attempt_handin(self.tables, 'a1', 1), job['handin_id'])

    def test_report_queue_failure_does_not_block_the_result(self):
        from parentsense_cloud.common.ddb import WindowRow, attempt_key
        self.tables.windows.put(WindowRow.model_validate({
            "assignment_id": "a1", "attempt": 1, "started_at": NOW - timedelta(minutes=5), "ended_at": NOW,
            "end_state": "SUBMITTED", "phone_parked_seconds": 0, "handin_id": None,
            "clock_unsynced": False, "lock_violations": 0,
            "conditions": {"temperature_c_avg": None, "humidity_percent_avg": None, "noise_dbfs_avg": None,
                           "posture_good_ratio": None, "motion_episodes": None, "posture_warnings": 0},
            "totals": {"seconds": dict.fromkeys(
                ("on_task", "screen", "off_task", "break", "unverified", "paused", "offline"), 60,
            ), "unverified_by_reason": {}},
        }, strict=False), "a1", attempt_key(1))
        with patch.dict("os.environ", {"REPORT_LAMBDA_NAME": "ps-test-report"}), \
                patch("parentsense_cloud.report.invoke._client") as client:
            client.return_value.invoke.side_effect = OSError("denied")
            self.create(0, "mark_done")
        client.return_value.invoke.assert_called_once()
        self.assertEqual(self.result().verdict.completion, "SELF_REPORTED")

    def test_legacy_submission_can_be_found_by_attempt(self):
        from parentsense_cloud.handin.storage import attempt_handin
        job = self.create(0, 'mark_done')
        self.tables.handins.table.delete_item(Key={'pk': 'attempt#a1#1'})
        self.assertEqual(attempt_handin(self.tables, 'a1', 1), job['handin_id'])
        self.assertIsNone(attempt_handin(self.tables, 'a1', 2))

    def test_invalid_model_output(self):
        self.stub_answer("A prose answer.")
        handler(self.upload(self.create(), 0), None)
        verdict = self.result().verdict
        self.assertEqual((verdict.completion, verdict.confidence), ("UNCLEAR", 0))

    def test_gemini_checks_all_pages_and_publishes_the_verdict(self):
        job = self.create(2)
        answer = {
            "matches_subject": "YES", "completion": "PARTIAL", "confidence": 0.9,
            "material": "worksheet", "evidence": "Three questions are blank.",
        }
        self.stub_answer(json.dumps(answer))
        handler(self.upload(job, 0), None)
        self.session.request.assert_not_called()
        event = self.upload(job, 1)
        handler(event, None)
        handler(event, None)

        self.session.request.assert_called_once()
        parts = self.session.request.call_args.kwargs["json"]["contents"][0]["parts"]
        self.assertEqual([base64.b64decode(part["inlineData"]["data"]) for part in parts[1:]], [JPEG, JPEG])
        self.assertEqual(self.result().verdict.completion, "PARTIAL")

    def test_gemini_outage_publishes_unclear_for_guardian_review(self):
        self.session.request.side_effect = requests.Timeout()
        handler(self.upload(self.create(), 0), None)
        verdict = self.result().verdict
        self.assertEqual(verdict.completion, "UNCLEAR")
        self.assertEqual(verdict.evidence, "The automatic check was unavailable. Review the photos.")

    def test_brief_returns_the_description_for_its_own_desk(self):
        url = f"/v1/devices/{self.thing}/assignments/a1/brief"
        self.assertEqual(self.device_api.get(url).json(), {"assignment_id": "a1", "description": None})
        self.tables.assignments.put(
            self.assignment.model_copy(update={"description": "Exercises 1-12."}), self.thing, "a1",
        )
        response = self.device_api.get(url)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"assignment_id": "a1", "description": "Exercises 1-12."})

    def test_brief_is_not_found_for_unknown_or_foreign_assignments(self):
        other = self.assignment.model_copy(update={"assignment_id": "b1", "thing_id": "desk2", "household_id": "h2"})
        self.tables.assignments.put(other, "desk2", "b1")
        for thing, assignment in ((self.thing, "nope"), (self.thing, "b1"), ("desk2", "a1"), ("ghost", "a1")):
            with self.subTest(thing=thing, assignment=assignment):
                response = self.device_api.get(f"/v1/devices/{thing}/assignments/{assignment}/brief")
                self.assertEqual(response.status_code, 404, response.text)

    def test_brief_is_not_served_to_an_unpaired_desk(self):
        self.tables.devices.put(self.device.model_copy(update={"pairing_pending": True}), self.thing)
        self.assertEqual(self.device_api.get(f"/v1/devices/{self.thing}/assignments/a1/brief").status_code, 404)

    def submission(self, handin_id):
        from parentsense_cloud.handin.storage import submissions
        return submissions(self.tables).get(handin_id)

    def decide(self, handin_id, note):
        self.tables.handins.table.update_item(
            Key={"pk": handin_id}, UpdateExpression="SET decision = :d",
            ExpressionAttributeValues={":d": {"action": "REDO", "due_by": NOW.isoformat(), "note": note}},
        )

    def test_submission_copies_the_description_and_has_no_redo_note_on_a_first_attempt(self):
        self.tables.assignments.put(
            self.assignment.model_copy(update={"description": "Exercises 1-12."}), self.thing, "a1",
        )
        stored = self.submission(self.create()["handin_id"])
        self.assertEqual((stored.description, stored.redo_note), ("Exercises 1-12.", None))

    def test_redo_attempt_carries_the_guardians_note_from_the_previous_decision(self):
        self.decide(self.create(0, "mark_done")["handin_id"], "Show your working")
        self.tables.assignments.put(
            self.assignment.model_copy(update={"redo_count": 1, "description": "Exercises 1-12."}), self.thing, "a1",
        )
        stored = self.submission(self.create(0, "mark_done")["handin_id"])
        self.assertEqual(stored.attempt, 2)
        self.assertEqual((stored.description, stored.redo_note), ("Exercises 1-12.", "Show your working"))

    def test_redo_without_a_note_has_no_redo_note(self):
        self.decide(self.create(0, "mark_done")["handin_id"], None)
        self.tables.assignments.put(self.assignment.model_copy(update={"redo_count": 1}), self.thing, "a1")
        self.assertIsNone(self.submission(self.create(0, "mark_done")["handin_id"]).redo_note)

    def sent_context(self, **updates):
        self.tables.assignments.put(self.assignment.model_copy(update=updates), self.thing, "a1")
        self.stub_answer(json.dumps({
            "matches_subject": "YES", "completion": "COMPLETE", "confidence": 0.9, "material": None, "evidence": None,
        }))
        handler(self.upload(self.create(), 0), None)
        parts = self.session.request.call_args.kwargs["json"]["contents"][0]["parts"]
        return json.loads(parts[0]["text"])

    def test_the_model_context_leaves_out_missing_description_and_redo_note(self):
        self.assertEqual(
            self.sent_context(),
            {"title": "Fractions worksheet", "subject": "Math", "work_type": "paper"},
        )

    def test_the_model_context_carries_description_and_redo_note(self):
        self.decide(self.create(0, "mark_done")["handin_id"], "Show your working")
        context = self.sent_context(redo_count=1, description="Exercises 1-12.")
        self.assertEqual(context["description"], "Exercises 1-12.")
        self.assertEqual(context["redo_note"], "Show your working")

    def test_late_flag(self):
        late = self.assignment.model_copy(update={"due_by": NOW - timedelta(hours=1)})
        self.tables.assignments.put(late, self.thing, "a1")
        self.create(0, "mark_done")
        self.assertTrue(self.result().verdict.late)
