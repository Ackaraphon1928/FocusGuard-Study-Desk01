import unittest
from unittest.mock import patch

import boto3
from fastapi.testclient import TestClient
from moto import mock_aws

from parentsense_cloud.common.config import TABLE_KEYS, load_config
from parentsense_cloud.common.ddb import Tables, get_tables
from parentsense_cloud.common.iot import Shadows, get_shadows
from parentsense_cloud.portal.app import create_portal_app


class CloudTestCase(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {
            "STAGE": "test",
            "AWS_DEFAULT_REGION": "us-east-1",
            "AWS_CONFIG_FILE": "/dev/null",
            "AWS_SHARED_CREDENTIALS_FILE": "/dev/null",
            "AWS_EC2_METADATA_DISABLED": "true",
            "AWS_IGNORE_CONFIGURED_ENDPOINT_URLS": "true",
            "IOT_DATA_ENDPOINT": "",
            "INFLUX_URL": "",
        }))
        self.enterContext(mock_aws())
        self.config = load_config()
        self.tables = Tables(self.config)
        indexes = {
            "devices": ("by_household", "household_id"),
            "assignments": ("by_id", "assignment_id"),
            "handins": ("by_assignment", "assignment_id"),
        }
        for name, composite in TABLE_KEYS.items():
            keys = [{"AttributeName": "pk", "KeyType": "HASH"}]
            if composite:
                keys.append({"AttributeName": "sk", "KeyType": "RANGE"})
            attributes = [{"AttributeName": item["AttributeName"], "AttributeType": "S"} for item in keys]
            extras = {}
            if name in indexes:
                index, field = indexes[name]
                attributes.append({"AttributeName": field, "AttributeType": "S"})
                extras["GlobalSecondaryIndexes"] = [{
                    "IndexName": index,
                    "KeySchema": [{"AttributeName": field, "KeyType": "HASH"}],
                    "Projection": {"ProjectionType": "ALL"},
                }]
            self.tables.resource.create_table(
                TableName=self.config.table_names[name], KeySchema=keys,
                AttributeDefinitions=attributes, BillingMode="PAY_PER_REQUEST", **extras,
            )
        self.shadows = Shadows(self.config)
        self.iot = boto3.client("iot")
        app = create_portal_app()
        app.dependency_overrides[get_tables] = lambda: self.tables
        app.dependency_overrides[get_shadows] = lambda: self.shadows
        self.portal = self.enterContext(TestClient(app))
        self.guardian = {"X-Test-User": "guardian"}

    def seed_paired_desk(self):
        from parentsense_cloud.common.ddb import DeviceRow, MembershipRow
        from parentsense_cloud.portal.views import Household
        from parentsense_contracts.family import AgeProfile, default_rules

        self.thing = "desk1"
        self.iot.create_thing(thingName=self.thing)
        self.tables.households.put(Household(household_id="h1", name="Home", timezone="Asia/Bangkok"), "h1")
        self.tables.memberships.put(MembershipRow(), "guardian", "h1")
        self.device = DeviceRow(
            thing_id=self.thing, household_id="h1", student_id="s1",
            family=default_rules(AgeProfile.lower_secondary),
        )
        self.tables.devices.put(self.device, self.thing)
