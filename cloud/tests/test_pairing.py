import hashlib
from datetime import UTC, datetime, timedelta

from base import CloudTestCase
from parentsense_cloud.pairing.handler import handler
from parentsense_contracts.family import AgeProfile


class PairingTests(CloudTestCase):
    def setUp(self):
        super().setUp()
        self.home = self.create_home(self.guardian)
        self.student = self.create_student(self.home, self.guardian)
        self.thing = "desk1"
        self.iot.create_thing(thingName=self.thing)
        self.code_hash = hashlib.sha256(b"K7Q2M9XD").hexdigest()

    def create_home(self, headers):
        response = self.portal.post("/v1/households", json={"name": "Home"}, headers=headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["timezone"], "Asia/Bangkok")
        return response.json()["household_id"]

    def create_student(self, home, headers):
        response = self.portal.post(
            f"/v1/households/{home}/students",
            json={"display_name": "Ploy", "grade": "M2"}, headers=headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["age_profile"], "lower_secondary")
        return response.json()["student_id"]

    def report_code(self, offset=600):
        handler({
            "thing_id": self.thing,
            "pairing": {
                "code_hash": self.code_hash,
                "expires_at": (datetime.now(UTC) + timedelta(seconds=offset)).isoformat(),
            },
        }, None)

    def pair(self, code="k7q2-m9xd", home=None, student=None, headers=None):
        return self.portal.post(
            f"/v1/households/{home or self.home}/devices/pair",
            json={"code": code, "student_id": student or self.student},
            headers=headers or self.guardian,
        )

    def test_household_and_student(self):
        me = self.portal.get("/v1/me", headers=self.guardian).json()
        self.assertEqual(me["households"][0]["household_id"], self.home)
        self.assertEqual(me["households"][0]["role"], "guardian")

    def test_pair_code_and_publish_family_rules(self):
        self.report_code()
        self.assertEqual(self.tables.pairing_codes.get(self.code_hash).thing_id, self.thing)
        self.assertIsNone(self.tables.devices.get(self.thing).household_id)
        response = self.pair()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["thing_id"], self.thing)
        desired, _ = self.shadows.get_settings(self.thing)
        self.assertEqual(desired.family.age_profile, AgeProfile.lower_secondary)
        self.assertEqual(desired.config_version, 1)
        self.assertIsNone(self.tables.pairing_codes.get(self.code_hash))
        self.report_code()
        self.assertIsNone(self.tables.pairing_codes.get(self.code_hash))
        me = self.portal.get("/v1/me", headers=self.guardian).json()
        self.assertEqual(me["households"][0]["devices"], [response.json()])

    def test_expired_code_not_found(self):
        self.report_code(offset=-5)
        self.assertEqual(self.pair().status_code, 404)

    def test_sixth_wrong_try_rate_limited(self):
        self.assertEqual([self.pair("invalid").status_code for _ in range(6)], [404] * 5 + [429])

    def test_already_paired_elsewhere(self):
        self.report_code()
        self.assertEqual(self.pair().status_code, 200)
        # A second code was issued before the desk knew pairing was done.
        self.tables.pairing_codes.table.put_item(Item={
            "pk": self.code_hash, "thing_id": self.thing,
            "expires_at": int(datetime.now(UTC).timestamp()) + 600,
        })
        other = {"X-Test-User": "another-guardian"}
        home = self.create_home(other)
        student = self.create_student(home, other)
        self.assertEqual(self.pair(home=home, student=student, headers=other).status_code, 409)
