from unittest.mock import patch

from fastapi import HTTPException, Request

from base import CloudTestCase
from parentsense_cloud.common.auth import current_user
from parentsense_cloud.common.ddb import DeviceRow, MembershipRow
from parentsense_cloud.portal.views import Household


class AuthTests(CloudTestCase):
    def setUp(self):
        super().setUp()
        self.tables.households.put(Household(household_id="h1", name="Home", timezone="Asia/Bangkok"), "h1")
        self.tables.memberships.put(MembershipRow(), "guardian", "h1")
        self.tables.devices.put(DeviceRow(thing_id="desk1", household_id="h1"), "desk1")

    def test_member_can_read(self):
        self.assertEqual(self.portal.get("/v1/households/h1/students", headers=self.guardian).json(), [])

    def test_foreign_household_and_device_are_hidden(self):
        outsider = {"X-Test-User": "outsider"}
        for path in ("/v1/households/h1/students", "/v1/devices/desk1/status"):
            with self.subTest(path=path):
                self.assertEqual(self.portal.get(path, headers=outsider).status_code, 404)

    def test_requires_identity(self):
        self.assertEqual(self.portal.get("/v1/households/h1/students").status_code, 401)

    def test_only_test_stage_accepts_header_and_gateway_jwt_wins(self):
        scope = {
            "type": "http",
            "headers": [(b"x-test-user", b"spoofed")],
            "aws.event": {"requestContext": {"authorizer": {"jwt": {"claims": {"sub": "signed-in"}}}}},
        }
        self.assertEqual(current_user(Request(scope)), "signed-in")
        with patch.dict("os.environ", {"STAGE": "prod"}):
            with self.assertRaises(HTTPException) as error:
                current_user(Request({"type": "http", "headers": scope["headers"]}))
        self.assertEqual(error.exception.status_code, 401)
