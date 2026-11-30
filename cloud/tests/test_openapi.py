import json
import unittest
from pathlib import Path

from parentsense_cloud.device.app import create_device_app
from parentsense_cloud.openapi import render_openapi
from parentsense_cloud.portal.app import create_portal_app

OPENAPI = Path(__file__).resolve().parents[1] / "openapi"


class OpenAPITests(unittest.TestCase):
    def test_portal_contract(self):
        app = create_portal_app()
        self.assertEqual(
            {route.operation_id for route in app.routes if hasattr(route, "operation_id")},
            {
                "getMe", "createHousehold", "listStudents", "createStudent", "pairDevice",
                "getDeviceStatus", "listAssignments", "createAssignment", "updateAssignment",
                "cancelAssignment", "getReport", "getHandin", "decideHandin", "listEvidence",
                "deleteEvidence", "getSettings", "updateSettings", "sendCommand", "getCommand",
                "getWeekly",
            },
        )
        schema = json.loads(render_openapi(app))
        self.assertIn("Report", schema["components"]["schemas"])
        self.assertIn("DeviceStatus", schema["components"]["schemas"])

    def test_device_contract(self):
        app = create_device_app()
        self.assertEqual(
            {route.operation_id for route in app.routes if hasattr(route, "operation_id")},
            {"visionCheck", "createHandin", "submitHandin", "createEvidence", "disputeEvidence"},
        )
        self.assertEqual(
            json.loads(render_openapi(app))["paths"]["/v1/devices/{thingId}/handins/{handin_id}/submit"]
            ["post"]["responses"].keys(),
            {"202", "422"},
        )

    def test_committed_exports(self):
        for name, factory in (("portal", create_portal_app), ("device", create_device_app)):
            with self.subTest(name=name):
                self.assertEqual((OPENAPI / f"{name}.json").read_text(), render_openapi(factory()))
