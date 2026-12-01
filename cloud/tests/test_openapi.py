import json
import unittest
from pathlib import Path

from parentsense_cloud.device.app import create_device_app
from parentsense_cloud.openapi import render_openapi
from parentsense_cloud.portal.app import create_portal_app

OPENAPI = Path(__file__).resolve().parents[1] / "openapi"


def operation_ids(schema):
    return {
        operation["operationId"]
        for path in schema["paths"].values()
        for operation in path.values()
    }


class OpenAPITests(unittest.TestCase):
    def test_portal_contract(self):
        schema = json.loads(render_openapi(create_portal_app()))
        self.assertEqual(
            operation_ids(schema),
            {
                "getMe", "createHousehold", "listStudents", "createStudent", "pairDevice",
                "getDeviceStatus", "listAssignments", "createAssignment", "updateAssignment",
                "cancelAssignment", "getReport", "getHandin", "decideHandin", "listEvidence",
                "deleteEvidence", "getSettings", "updateSettings", "sendCommand", "getCommand",
                "listNudgePresets", "getWeekly",
            },
        )
        self.assertIn("Report", schema["components"]["schemas"])
        self.assertIn("DeviceStatus", schema["components"]["schemas"])

    def test_device_contract(self):
        schema = json.loads(render_openapi(create_device_app()))
        self.assertEqual(
            operation_ids(schema),
            {"visionCheck", "getAssignmentBrief", "createHandin", "submitHandin", "createEvidence", "disputeEvidence"},
        )
        self.assertEqual(
            schema["paths"]["/v1/devices/{thingId}/handins/{handin_id}/submit"]
            ["post"]["responses"].keys(),
            {"202", "422"},
        )

    def test_committed_exports(self):
        for name, factory in (("portal", create_portal_app), ("device", create_device_app)):
            with self.subTest(name=name):
                self.assertEqual((OPENAPI / f"{name}.json").read_text(), render_openapi(factory()))
