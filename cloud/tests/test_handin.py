import base64
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, unquote, urlsplit
from unittest.mock import Mock, patch

import boto3
import requests
from botocore.stub import ANY, Stubber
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
            "MEDIA_BUCKET": "school-media", "BEDROCK_VISION_MODEL_ID": "test-model",
        }))
        self.iot_data = self.enterContext(patch("parentsense_cloud.handin.storage.iot_data", return_value=Mock()))
        self.bedrock = boto3.client("bedrock-runtime")
        self.bedrock_stub = self.enterContext(Stubber(self.bedrock))
        self.runtime = self.enterContext(patch("parentsense_cloud.handin.handler.bedrock_runtime", return_value=self.bedrock))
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

    def stub_answer(self, content):
        self.bedrock_stub.add_response("converse", {
            "output": {"message": {"role": "assistant", "content": content}},
            "stopReason": "tool_use",
            "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
            "metrics": {"latencyMs": 10},
        }, {
            "modelId": "test-model", "system": ANY, "messages": ANY,
            "toolConfig": ANY, "inferenceConfig": {"temperature": 0, "maxTokens": 400},
        })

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

    def test_waits_for_all_pages(self):
        job = self.create(2)
        handler(self.upload(job, 0), None)
        self.runtime.assert_not_called()
        self.stub_answer([{"toolUse": {
            "toolUseId": "answer", "name": "report_handin", "input": {
                "matches_subject": "YES", "completion": "MOSTLY", "confidence": 0.82,
                "material": "worksheet", "evidence": "The final problem is blank.",
            },
        }}])
        event = self.upload(job, 1)
        handler(event, None)
        handler(event, None)
        self.runtime.assert_called_once()
        self.bedrock_stub.assert_no_pending_responses()
        self.assertEqual(self.result().verdict.completion, "MOSTLY")

    def test_invalid_model_output(self):
        self.stub_answer([{"text": "A prose answer."}])
        handler(self.upload(self.create(), 0), None)
        verdict = self.result().verdict
        self.assertEqual((verdict.completion, verdict.confidence), ("UNCLEAR", 0))

    def test_gemini_checks_all_pages_and_publishes_the_verdict(self):
        job = self.create(2)
        answer = {
            "matches_subject": "YES", "completion": "PARTIAL", "confidence": 0.9,
            "material": "worksheet", "evidence": "Three questions are blank.",
        }
        session = Mock()
        session.request.return_value.json.return_value = {"candidates": [{
            "finishReason": "STOP", "content": {"parts": [{"text": json.dumps(answer)}]},
        }]}
        with (
            patch.dict("os.environ", {"HANDIN_GEMINI_PROJECT": "test-project"}),
            patch("parentsense_cloud.handin.gemini._session", return_value=session),
        ):
            handler(self.upload(job, 0), None)
            session.request.assert_not_called()
            event = self.upload(job, 1)
            handler(event, None)
            handler(event, None)

        self.runtime.assert_not_called()
        session.request.assert_called_once()
        parts = session.request.call_args.kwargs["json"]["contents"][0]["parts"]
        self.assertEqual([base64.b64decode(part["inlineData"]["data"]) for part in parts[1:]], [JPEG, JPEG])
        self.assertEqual(self.result().verdict.completion, "PARTIAL")

    def test_gemini_outage_publishes_unclear_for_guardian_review(self):
        session = Mock()
        session.request.side_effect = requests.Timeout()
        with (
            patch.dict("os.environ", {"HANDIN_GEMINI_PROJECT": "test-project"}),
            patch("parentsense_cloud.handin.gemini._session", return_value=session),
        ):
            handler(self.upload(self.create(), 0), None)

        self.runtime.assert_not_called()
        verdict = self.result().verdict
        self.assertEqual(verdict.completion, "UNCLEAR")
        self.assertEqual(verdict.evidence, "The automatic check was unavailable. Review the photos.")

    def test_late_flag(self):
        late = self.assignment.model_copy(update={"due_by": NOW - timedelta(hours=1)})
        self.tables.assignments.put(late, self.thing, "a1")
        self.create(0, "mark_done")
        self.assertTrue(self.result().verdict.late)
