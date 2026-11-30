"""The local ParentSense assignment API shape is frozen (spec v3 section 9)."""

import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import create_app
from backend.openapi import export

ENV = {
    "HARDWARE_PROFILE": "none", "MQTT_ENABLED": "false", "INFLUX_URL": "",
    "INFLUX_TOKEN": "", "GEMINI_SUMMARY_PROJECT": "", "CHAIR_ENABLED": "false",
    "VISION_AUTOSTART": "false",
}

# (method, path, operation id, success status, response schema name or None)
ROUTES = (
    ("get", "/api/assignments", "listAssignments", "200", "AssignmentView"),
    ("post", "/api/assignments/{assignment_id}/seen", "markSeen", "200", "AssignmentView"),
    ("post", "/api/assignments/{assignment_id}/start", "startAssignment", "200", "AssignmentView"),
    ("post", "/api/assignments/{assignment_id}/pause", "pauseAssignment", "200", "AssignmentView"),
    ("post", "/api/assignments/{assignment_id}/resume", "resumeAssignment", "200", "AssignmentView"),
    ("post", "/api/assignments/{assignment_id}/finish", "finishAssignment", "200", "AssignmentView"),
    ("get", "/api/assignments/{assignment_id}/ledger", "getLedger", "200", "LedgerView"),
    ("get", "/api/family-rules", "getFamilyRules", "200", "FamilyRulesView"),
    ("get", "/api/guardian-view", "getGuardianView", "200", "GuardianView"),
    ("get", "/api/pairing", "getPairing", "200", "PairingView"),
    ("post", "/api/checks/now", "checkNow", "202", "CheckStatus"),
    ("get", "/api/checks/current", "getCurrentCheck", "200", "CheckStatus"),
    ("post", "/api/admin/pin", "setPin", "204", None),
    ("post", "/api/admin/unlock", "adminUnlock", "200", "AdminSession"),
)
ERRORS = {"404", "409", "423", "429"}
MEDIA_ROUTES = (
    ("post", "/api/assignments/{assignment_id}/handin", "beginHandin", "200", "HandinView"),
    ("delete", "/api/assignments/{assignment_id}/handin", "cancelHandin", "204", None),
    ("post", "/api/handin/{handin_id}/capture", "captureHandinPage", "200", "HandinView"),
    ("get", "/api/handin/{handin_id}/pages/{n}", "getHandinPage", "200", "image/jpeg"),
    ("delete", "/api/handin/{handin_id}/pages/{n}", "deleteHandinPage", "204", None),
    ("post", "/api/handin/{handin_id}/submit", "submitHandin", "200", "HandinView"),
    ("get", "/api/handin/{handin_id}", "getHandin", "200", "HandinView"),
    ("get", "/api/handin/preview", "getHandinPreview", "200", "image/jpeg"),
    ("get", "/api/evidence", "listEvidence", "200", "EvidenceView"),
    ("get", "/api/evidence/{evidence_id}/image", "getEvidenceImage", "200", "image/jpeg"),
    ("post", "/api/evidence/{evidence_id}/dispute", "disputeEvidence", "204", None),
)
GUARDED = (
    ("post", "/api/mode"), ("post", "/api/vision/input"), ("post", "/api/vision/preview"),
    ("post", "/api/demo"), ("post", "/api/demo/vision-source"), ("patch", "/api/settings"),
    ("post", "/api/vision/start"), ("post", "/api/vision/stop"), ("post", "/api/vision/calibrate"),
    ("post", "/api/vision/view"),
)


def exported() -> dict[str, Any]:
    import json

    with tempfile.TemporaryDirectory() as directory:
        output = Path(directory) / "openapi.json"
        export(output)
        return json.loads(output.read_text(encoding="utf-8"))


def schema_names(node: Any) -> set[str]:
    """Every component schema name referenced anywhere under ``node``."""
    if isinstance(node, dict):
        found = {node["$ref"].rsplit("/", 1)[-1]} if "$ref" in node else set()
        for value in node.values():
            found |= schema_names(value)
        return found
    if isinstance(node, list):
        found: set[str] = set()
        for value in node:
            found |= schema_names(value)
        return found
    return set()


class ApiContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, ENV):
            cls.document = exported()

    def test_routes_in_openapi(self):
        for method, path, operation_id, success, schema in ROUTES + MEDIA_ROUTES:
            with self.subTest(method=method, path=path):
                operation = self.document["paths"][path][method]
                self.assertEqual(operation["operationId"], operation_id)
                self.assertIn(success, operation["responses"])
                if schema is None:
                    self.assertNotIn("content", operation["responses"][success])
                elif schema == "image/jpeg":
                    self.assertEqual(
                        operation["responses"][success]["content"][schema]["schema"],
                        {"type": "string", "format": "binary"},
                    )
                else:
                    self.assertIn(schema, schema_names(operation["responses"][success]))

    def test_errors_declare_a_detail_body(self):
        for method, path, operation_id, _success, _schema in ROUTES:
            with self.subTest(operation=operation_id):
                responses = self.document["paths"][path][method]["responses"]
                expected = ERRORS | ({"401"} if operation_id == "adminUnlock" else set())
                self.assertLessEqual(expected, set(responses))
                for status in expected:
                    self.assertIn("ErrorDetail", schema_names(responses[status]))
        detail = self.document["components"]["schemas"]["ErrorDetail"]
        self.assertEqual(detail["required"], ["detail"])

    def test_list_response_is_an_array_of_assignment_views(self):
        schema = self.document["paths"]["/api/assignments"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
        self.assertEqual(schema["type"], "array")
        self.assertEqual(schema["items"]["$ref"], "#/components/schemas/AssignmentView")

    def test_view_fields(self):
        schemas = self.document["components"]["schemas"]
        expected = {
            "LiveStatus": {"category", "reason", "since", "elapsed_seconds", "remaining_seconds"},
            "LedgerView": {"assignment_id", "attempt", "totals", "runs", "provisional_seconds"},
            "FamilyRulesView": {"rules", "locked", "paired"},
            "GuardianView": {"rules", "active", "sharing_paused", "shares"},
            "PairingView": {"paired", "pin_set", "code", "expires_at", "household_name", "student_name"},
            "AdminSession": {"expires_at"},
            "CheckStatus": {
                "check_id", "state", "trigger", "opened_at", "by_guardian", "last", "ai_images", "budget_left_today",
            },
            "PinRequest": {"pin"},
            "HandinView": {"handin_id", "assignment_id", "method", "pages", "status", "error", "verdict", "decision"},
            "EvidenceView": {
                "evidence_id", "assignment_id", "attempt", "kind", "label", "at",
                "disputed", "dispute_note", "uploaded", "notice_seconds_left",
            },
        }
        for name, fields in expected.items():
            with self.subTest(schema=name):
                self.assertEqual(set(schemas[name]["properties"]), fields)
        view = schemas["AssignmentView"]["properties"]
        self.assertLessEqual({"assignment_id", "state", "ledger", "current"}, set(view))

    def test_check_status_states(self):
        state = self.document["components"]["schemas"]["CheckStatus"]["properties"]["state"]
        self.assertEqual(state["enum"], ["idle", "checking", "sent_to_cloud"])

    def test_sensors_carry_the_activity_fields(self):
        sensors = self.document["components"]["schemas"]["SensorSnapshot"]["properties"]
        self.assertLessEqual(
            {"activity", "activity_confidence", "activity_tier", "activity_check_id", "phone_parked"}, set(sensors),
        )

    def test_activity_is_an_engine_source_and_a_snapshot_field(self):
        from backend.engine import FocusGuardEngine
        from backend.models import ACTIVITY_SOURCE, SOURCES
        from backend.storage import Store

        self.assertIn(ACTIVITY_SOURCE, SOURCES)
        self.assertEqual(ACTIVITY_SOURCE, "activity")
        sensors = FocusGuardEngine(Store(":memory:"), mode="hardware", now=1000.0).state(1000.0)["sensors"]
        for key in ("activity", "activity_confidence", "activity_tier", "activity_check_id", "phone_parked"):
            self.assertIsNone(sensors[key])
        devices = FocusGuardEngine(Store(":memory:"), mode="hardware", now=1000.0).state(1000.0)["devices"]
        self.assertNotIn("activity", [device["id"] for device in devices])

    def test_pin_request_is_six_digits(self):
        pin = self.document["components"]["schemas"]["PinRequest"]["properties"]["pin"]
        self.assertEqual(pin["pattern"], r"^\d{6}$")

    def test_disabled_app_has_no_parentsense_routes(self):
        with patch.dict(os.environ, {**ENV, "PARENTSENSE_ENABLED": "false"}):
            paths = create_app(db_path=":memory:", mode="demo", background=False).openapi()["paths"]
        for _method, path, *_rest in ROUTES + MEDIA_ROUTES:
            self.assertNotIn(path, paths)

    def test_enabled_app_validates_request_bodies(self):
        with tempfile.TemporaryDirectory() as frontend, patch.dict(os.environ, {**ENV, "PARENTSENSE_ENABLED": "true"}):
            app = create_app(db_path=":memory:", mode="demo", background=False, frontend_dir=frontend)
            with TestClient(app) as client:
                self.assertEqual(client.get("/api/assignments").status_code, 200)
                self.assertEqual(client.post("/api/admin/unlock", json={"pin": "12345"}).status_code, 422)
                self.assertEqual(client.post("/api/admin/pin", json={"pin": "12345a"}).status_code, 422)

    def test_guarded_engine_routes_declare_the_lock_in_both_apps(self):
        for flag in ("true", "false"):
            with patch.dict(os.environ, {**ENV, "PARENTSENSE_ENABLED": flag}):
                paths = create_app(db_path=":memory:", mode="demo", background=False).openapi()["paths"]
            for method, path in GUARDED:
                with self.subTest(enabled=flag, route=f"{method} {path}"):
                    responses = paths[path][method]["responses"]
                    self.assertIn("ErrorDetail", schema_names(responses["423"]))
                    self.assertEqual("401" in responses, path == "/api/settings")


if __name__ == "__main__":
    unittest.main()
