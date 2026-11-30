from base64 import urlsafe_b64encode
from datetime import UTC, datetime, timedelta
from urllib.parse import unquote, urlsplit
from uuid import uuid4
from unittest.mock import patch

import boto3
from fastapi.testclient import TestClient

from base import CloudTestCase
from parentsense_cloud.common.ddb import AssignmentRow
from parentsense_cloud.device.app import create_device_app
from parentsense_contracts.family import EvidencePhotoRules


class EvidenceTests(CloudTestCase):
    def setUp(self):
        super().setUp()
        self.seed_paired_desk()
        self.at = datetime(2026, 12, 1, 12, tzinfo=UTC)
        assignment = AssignmentRow.model_validate({
            "assignment_id": "a1", "household_id": "h1", "thing_id": self.thing, "student_id": "s1",
            "created_by": "guardian", "title": "Read the chapter", "subject": "English",
            "work_type": "paper", "kind": "study_block", "expected_minutes": 30, "state": "ACTIVE",
            "start_after": self.at - timedelta(minutes=15), "due_by": self.at + timedelta(minutes=45),
            "handin_methods": [], "handin_default": None, "allow_late": False,
        }, strict=False)
        self.tables.assignments.put(assignment, self.thing, "a1")
        self.enterContext(patch.dict("os.environ", {"MEDIA_BUCKET": "school-media"}))
        self.s3 = boto3.client("s3")
        self.s3.create_bucket(Bucket="school-media")
        self.api = self.enterContext(TestClient(create_device_app()))
        self.evidence_id = f"ev-{uuid4().hex}--1--{urlsafe_b64encode(b'a1').decode().rstrip('=')}"
        self.path = f"/v1/devices/{self.thing}/evidence"
        self.key = f"evidence/h1/a1/{self.evidence_id}.jpg"

    def create(self, kind="posture"):
        return self.api.post(self.path, json={
            "evidence_id": self.evidence_id, "assignment_id": "a1", "kind": kind,
            "label": "POSTURE_WARNING", "at": self.at.isoformat(), "bytes": 4,
        })

    def enable_posture(self):
        family = self.device.family.model_copy(update={"evidence_photos": EvidencePhotoRules(posture=True)})
        self.tables.devices.put(self.device.model_copy(update={"family": family}), self.thing)

    def test_kind_off_returns_403(self):
        response = self.create()
        self.assertEqual((response.status_code, response.json()["detail"]), (403, "This kind of evidence photo is off"))
        self.assertEqual(self.tables.evidence.query("a1"), [])

    def test_a_desk_that_is_not_ready_gets_a_retryable_409_not_a_veto(self):
        for update in ({"family": None}, {"pairing_pending": True}):
            with self.subTest(update):
                self.tables.devices.put(self.device.model_copy(update=update), self.thing)
                response = self.create()
                self.assertEqual(response.status_code, 409)
                self.assertNotEqual(response.json()["detail"], "This kind of evidence photo is off")
                self.assertEqual(self.tables.evidence.query("a1"), [])

    def test_registering_twice_is_idempotent(self):
        self.enable_posture()
        first, second = self.create(), self.create()
        self.assertEqual((first.status_code, second.status_code), (200, 200))
        self.assertEqual(len(self.tables.evidence.query("a1")), 1)

    def test_list_returns_scoped_urls_and_dispute_before_put(self):
        self.enable_posture()
        self.assertEqual(self.create().status_code, 200)
        self.assertEqual(self.api.post(f"{self.path}/{self.evidence_id}/dispute", json={
            "note": "It's a calculator",
        }).status_code, 204)
        self.assertEqual(self.create().status_code, 200)
        self.s3.put_object(Bucket="school-media", Key=self.key, Body=b"jpeg", ContentType="image/jpeg")
        response = self.portal.get("/v1/assignments/a1/evidence", headers=self.guardian)
        self.assertEqual(response.status_code, 200, response.text)
        photo = response.json()[0]
        self.assertEqual(photo["dispute_note"], "It's a calculator")
        self.assertIn(self.key, unquote(urlsplit(photo["url"]).path))
        report = self.portal.get("/v1/assignments/a1/report", headers=self.guardian)
        self.assertEqual(report.json()["evidence"][0]["evidence_id"], self.evidence_id)

    def test_delete_removes_object_and_item_and_audits(self):
        self.enable_posture()
        self.assertEqual(self.create().status_code, 200)
        self.s3.put_object(Bucket="school-media", Key=self.key, Body=b"jpeg")
        path = f"/v1/evidence/{self.evidence_id}"
        self.assertEqual(self.portal.delete(path, headers={"X-Test-User": "other"}).status_code, 404)
        self.assertEqual(self.portal.delete(path, headers=self.guardian).status_code, 204)
        self.assertEqual(self.s3.list_objects_v2(Bucket="school-media")["KeyCount"], 0)
        self.assertIsNone(self.tables.evidence.get("a1", self.evidence_id))
        self.assertEqual(self.tables.audit.query("h1")[0].action, "delete_evidence")
