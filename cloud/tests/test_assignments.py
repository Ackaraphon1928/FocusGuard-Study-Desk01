import json
from datetime import UTC, datetime, timedelta

from base import CloudTestCase
from parentsense_cloud.common.ddb import AssignmentRow, HandinRow
from parentsense_contracts.assignment import AssignmentState


class AssignmentTests(CloudTestCase):
    def setUp(self):
        super().setUp()
        self.seed_paired_desk()
        now = datetime.now(UTC)
        self.body = {
            "thing_id": self.thing,
            "kind": "homework",
            "title": "Fractions",
            "subject": "math",
            "work_type": "paper",
            "start_after": (now - timedelta(minutes=5)).isoformat(),
            "due_by": (now + timedelta(hours=2)).isoformat(),
            "expected_minutes": 45,
            "handin_methods": ["photo"],
            "handin_default": "photo",
            "allow_late": True,
        }

    def create(self, **updates):
        response = self.portal.post("/v1/assignments", json=self.body | updates, headers=self.guardian)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def list_items(self):
        return self.portal.get(f"/v1/assignments?thingId={self.thing}", headers=self.guardian).json()

    def report_version(self, version):
        self.shadows.client.update_thing_shadow(
            thingName=self.thing, shadowName="assignments",
            payload=json.dumps({"state": {"reported": {"version": version}}}).encode(),
        )

    def test_create_waits_for_reported_version(self):
        assignment = self.create()
        desired, _ = self.shadows.get_assignments(self.thing)
        self.assertEqual(desired.version, 1)
        self.assertEqual(desired.items[0].id, assignment["assignment_id"])
        self.assertEqual(self.list_items()[0]["sync"], "waiting_for_desk")
        self.report_version(1)
        self.assertEqual(self.list_items()[0]["sync"], "synced")

    def test_caps_items_by_due_time(self):
        due = datetime.fromisoformat(self.body["due_by"])
        assignments = [
            self.create(due_by=(due + timedelta(minutes=minutes)).isoformat())
            for minutes in reversed(range(21))
        ]
        desired, _ = self.shadows.get_assignments(self.thing)
        self.assertEqual([item.id for item in desired.items], [row["assignment_id"] for row in assignments[:0:-1]])

    def test_trims_multibyte_titles(self):
        for _ in range(20):
            self.create(title="ก" * 80)
        desired, _ = self.shadows.get_assignments(self.thing)
        self.assertGreater(len(desired.items), 0)
        self.assertLess(len(desired.items), 20)
        self.assertLessEqual(len(desired.model_dump_json().encode()), 7000)

    def test_edit_running_rejects_start_change_but_accepts_title(self):
        assignment = self.create()
        key = assignment["assignment_id"]
        row = AssignmentRow.model_validate(assignment, strict=False)
        self.tables.assignments.put(row.model_copy(update={"state": AssignmentState.ACTIVE}), self.thing, key)
        url = f"/v1/assignments/{key}"
        response = self.portal.patch(url, json={"start_after": self.body["due_by"]}, headers=self.guardian)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["detail"], "The assignment has already started.")
        self.assertEqual(self.portal.patch(url, json={"title": "New title"}, headers=self.guardian).status_code, 200)

    def test_description_is_optional_and_normalised(self):
        self.assertIsNone(self.create()["description"])
        self.assertIsNone(self.create(description="   ")["description"])
        created = self.create(description="  Exercises 1-12 on page 47.  ")
        self.assertEqual(created["description"], "Exercises 1-12 on page 47.")
        self.assertEqual(self.tables.assignments.get(self.thing, created["assignment_id"]).description,
                         "Exercises 1-12 on page 47.")
        self.assertIn("Exercises 1-12 on page 47.", [item["description"] for item in self.list_items()])

    def test_description_is_limited_to_500_characters(self):
        self.assertEqual(len(self.create(description="x" * 500)["description"]), 500)
        response = self.portal.post(
            "/v1/assignments", json=self.body | {"description": "x" * 501}, headers=self.guardian,
        )
        self.assertEqual(response.status_code, 422)

    def test_description_never_enters_the_shadow(self):
        self.create(description="Exercises 1-12 on page 47.")
        desired, _ = self.shadows.get_assignments(self.thing)
        self.assertNotIn("description", desired.items[0].model_dump())
        self.assertNotIn("Exercises", desired.model_dump_json())

    def test_description_can_be_set_changed_and_cleared_while_scheduled(self):
        key = self.create(start_after=(datetime.now(UTC) + timedelta(hours=1)).isoformat())["assignment_id"]
        url = f"/v1/assignments/{key}"

        def patch(body):
            return self.portal.patch(url, json=body, headers=self.guardian)

        self.assertEqual(patch({"description": "Show your working."}).json()["description"], "Show your working.")
        self.assertEqual(patch({"title": "Other"}).json()["description"], "Show your working.")
        self.assertEqual(patch({"description": "Page 47."}).json()["description"], "Page 47.")
        cleared = patch({"description": None})
        self.assertEqual(cleared.status_code, 200, cleared.text)
        self.assertIsNone(cleared.json()["description"])
        self.assertIsNone(self.tables.assignments.get(self.thing, key).description)
        self.assertIsNone(patch({"description": "  "}).json()["description"])
        self.assertEqual(patch({"description": "x" * 501}).status_code, 422)

    def test_description_cannot_change_once_started(self):
        assignment = self.create(description="Page 47.")
        key = assignment["assignment_id"]
        row = AssignmentRow.model_validate(assignment, strict=False)
        self.tables.assignments.put(row.model_copy(update={"state": AssignmentState.ACTIVE}), self.thing, key)
        url = f"/v1/assignments/{key}"
        response = self.portal.patch(url, json={"description": "Page 48."}, headers=self.guardian)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.portal.patch(url, json={"description": "Page 47."}, headers=self.guardian).status_code, 200)
        self.assertEqual(self.tables.assignments.get(self.thing, key).description, "Page 47.")

    def test_a_row_without_the_attribute_still_loads(self):
        key = self.create()["assignment_id"]
        self.tables.assignments.table.update_item(
            Key={"pk": self.thing, "sk": key}, UpdateExpression="REMOVE description",
        )
        self.assertIsNone(self.list_items()[0]["description"])

    def test_cancels_via_shadow(self):
        key = self.create()["assignment_id"]
        response = self.portal.delete(f"/v1/assignments/{key}", headers=self.guardian)
        self.assertEqual(response.status_code, 204)
        desired, _ = self.shadows.get_assignments(self.thing)
        self.assertEqual(desired.cancelled, (key,))
        self.assertEqual(desired.items, ())

    def test_cancelled_assignment_is_not_resurrected_after_ack(self):
        key = self.create()["assignment_id"]
        self.assertEqual(self.portal.delete(f"/v1/assignments/{key}", headers=self.guardian).status_code, 204)
        desired, _ = self.shadows.get_assignments(self.thing)
        self.report_version(desired.version)
        second = self.create(title="Second assignment")["assignment_id"]
        desired, _ = self.shadows.get_assignments(self.thing)
        self.assertEqual([item.id for item in desired.items], [second])
        self.assertEqual(
            self.portal.patch(f"/v1/assignments/{key}", json={"title": "Edited"}, headers=self.guardian).status_code,
            409,
        )

    def test_redo_requires_due_date_and_clears_applied_decision(self):
        key = self.create()["assignment_id"]
        row = self.tables.assignments.get(self.thing, key)
        self.tables.assignments.put(row.model_copy(update={"state": AssignmentState.SUBMITTED}), self.thing, key)
        self.tables.handins.put(HandinRow(assignment_id=key), "handin1")
        url = "/v1/handins/handin1/decision"
        response = self.portal.post(url, json={"action": "REDO"}, headers=self.guardian)
        self.assertEqual(response.status_code, 422)
        response = self.portal.post(url, json={
            "action": "REDO", "due_by": self.body["due_by"], "note": "Show your working",
        }, headers=self.guardian)
        self.assertEqual(response.status_code, 204, response.text)
        desired, _ = self.shadows.get_assignments(self.thing)
        self.assertEqual(desired.decisions[key].note, "Show your working")
        self.report_version(desired.version)
        self.create(title="Second assignment")
        desired, _ = self.shadows.get_assignments(self.thing)
        self.assertEqual(desired.decisions, {})

    def test_report_queue_failure_does_not_block_the_decision(self):
        from unittest.mock import patch
        from parentsense_cloud.common.ddb import WindowRow, attempt_key
        key = self.create()["assignment_id"]
        row = self.tables.assignments.get(self.thing, key)
        self.tables.assignments.put(row.model_copy(update={"state": AssignmentState.SUBMITTED}), self.thing, key)
        self.tables.handins.put(HandinRow(assignment_id=key), "handin1")
        now = datetime.now(UTC)
        self.tables.windows.put(WindowRow.model_validate({
            "assignment_id": key, "attempt": row.attempt, "started_at": now - timedelta(minutes=5), "ended_at": now,
            "end_state": "SUBMITTED", "phone_parked_seconds": 0, "handin_id": None,
            "clock_unsynced": False, "lock_violations": 0,
            "conditions": {"temperature_c_avg": None, "humidity_percent_avg": None, "noise_dbfs_avg": None,
                           "posture_good_ratio": None, "motion_episodes": None, "posture_warnings": 0},
            "totals": {"seconds": dict.fromkeys(
                ("on_task", "screen", "off_task", "break", "unverified", "paused", "offline"), 60,
            ), "unverified_by_reason": {}},
        }, strict=False), key, attempt_key(row.attempt))
        with patch.dict("os.environ", {"REPORT_LAMBDA_NAME": "ps-test-report"}), \
                patch("parentsense_cloud.report.invoke._client") as client:
            client.return_value.invoke.side_effect = OSError("denied")
            response = self.portal.post("/v1/handins/handin1/decision", json={"action": "ACCEPT"}, headers=self.guardian)
        self.assertEqual(response.status_code, 204, response.text)
        client.return_value.invoke.assert_called_once()

    def test_rejects_repeat(self):
        response = self.portal.post(
            "/v1/assignments", json=self.body | {"repeat": {"days": ["MON"]}}, headers=self.guardian,
        )
        self.assertEqual(response.status_code, 422)
