from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Literal, cast

import boto3
from boto3.dynamodb.conditions import ConditionBase, Key
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from parentsense_cloud.common.config import CloudConfig, load_config
from parentsense_cloud.portal.views import (
    CommandView,
    Household,
    LiveSnapshot,
    Narrative,
    Student,
    TimelineItem,
)
from parentsense_contracts.assignment import Assignment
from parentsense_contracts.evidence import EvidencePhoto
from parentsense_contracts.family import FamilyRules
from parentsense_contracts.handin import HandinVerdict
from parentsense_contracts.ledger import LedgerTotals, WindowSummary
from parentsense_contracts.mqtt import HealthMessage

if TYPE_CHECKING:
    from mypy_boto3_dynamodb.service_resource import DynamoDBServiceResource, Table
    from mypy_boto3_dynamodb.type_defs import QueryInputTableQueryTypeDef, TableAttributeValueTypeDef


def timestamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="microseconds")


def model_item(value: BaseModel) -> dict[str, TableAttributeValueTypeDef]:
    return cast(
        "dict[str, TableAttributeValueTypeDef]",
        json.loads(value.model_dump_json(), parse_float=Decimal),
    )


class MembershipRow(BaseModel):
    role: Literal["guardian"] = "guardian"


class DeviceRow(BaseModel):
    thing_id: str
    household_id: str | None = None
    student_id: str | None = None
    pairing_pending: bool = False
    last_seen: AwareDatetime | None = None
    health: HealthMessage | None = None
    family: FamilyRules | None = None
    live_revision: int | None = None
    live: LiveSnapshot = Field(default_factory=LiveSnapshot)


class PairingCodeRow(BaseModel):
    thing_id: str
    expires_at: int


class AssignmentRow(Assignment):
    model_config = ConfigDict(extra="ignore")

    included_version: int | None = None
    edit_version: int | None = None
    cancel_requested: bool = False
    redo_due_by: AwareDatetime | None = None
    event_ts: AwareDatetime | None = None
    event_order: str | None = None
    started_at: AwareDatetime | None = None
    totals: LedgerTotals | None = None
    handin_id: str | None = None

    def as_assignment(self) -> Assignment:
        return Assignment.model_validate(self.model_dump(include=set(Assignment.model_fields)))


class WindowRow(WindowSummary):
    model_config = ConfigDict(extra="ignore")

    event_ts: AwareDatetime | None = None
    event_order: str | None = None


class HandinRow(BaseModel):
    assignment_id: str
    verdict: HandinVerdict | None = None


class CommandRow(CommandView):
    thing_id: str
    household_id: str | None = None
    expires_at: int
    assignment_id: str | None = None
    attempt: int | None = None
    deadline_at: str | None = None


class DedupeRow(BaseModel):
    expires_at: int
    lease_until: int | None = None
    claim_id: str | None = None


class AuditRow(BaseModel):
    action: str
    at: AwareDatetime


class Repository[T: BaseModel]:
    def __init__(self, table: Table, model: type[T]) -> None:
        self.table = table
        self.model = model

    def parse(self, item: Mapping[str, object]) -> T:
        return self.model.model_validate(
            {key: value for key, value in item.items() if key not in ("pk", "sk")},
            strict=False,
        )

    def get(self, pk: str, sk: str | None = None) -> T | None:
        item = self.table.get_item(Key=self.key(pk, sk), ConsistentRead=True).get("Item")
        return self.parse(item) if item is not None else None

    def put(
        self, value: T, pk: str, sk: str | None = None, *,
        condition: ConditionBase | None = None,
    ) -> bool:
        item = model_item(value)
        item.update(self.key(pk, sk))
        if isinstance(value, DeviceRow):
            if value.household_id is None:
                del item["household_id"]
            if value.last_seen is not None:
                item["last_seen"] = timestamp(value.last_seen)
        elif isinstance(value, AssignmentRow) and value.event_ts is not None:
            item["event_ts"] = timestamp(value.event_ts)
        try:
            if condition is None:
                self.table.put_item(Item=item)
            else:
                self.table.put_item(Item=item, ConditionExpression=condition)
        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            return False
        return True

    def rows(
        self, pk: str, *, index: str | None = None, partition: str = "pk",
    ) -> Iterator[Mapping[str, object]]:
        options: QueryInputTableQueryTypeDef = {
            "KeyConditionExpression": Key(partition).eq(pk),
        }
        if index is None:
            options["ConsistentRead"] = True
        else:
            options["IndexName"] = index
        while True:
            page = self.table.query(**cast("QueryInputTableQueryTypeDef", options))
            yield from page.get("Items", [])
            last = page.get("LastEvaluatedKey")
            if not last:
                break
            options["ExclusiveStartKey"] = last

    def query(self, pk: str, *, index: str | None = None, partition: str = "pk") -> list[T]:
        return [self.parse(item) for item in self.rows(pk, index=index, partition=partition)]

    @staticmethod
    def key(pk: str, sk: str | None = None) -> dict[str, str]:
        return {"pk": pk} if sk is None else {"pk": pk, "sk": sk}


class Tables:
    def __init__(self, config: CloudConfig) -> None:
        self.resource = cast("DynamoDBServiceResource", boto3.resource("dynamodb"))
        table = self.resource.Table
        names = config.table_names

        self.households = Repository(table(names["households"]), Household)
        self.memberships = Repository(table(names["memberships"]), MembershipRow)
        self.students = Repository(table(names["students"]), Student)
        self.devices = Repository(table(names["devices"]), DeviceRow)
        self.pairing_codes = Repository(table(names["pairing_codes"]), PairingCodeRow)
        self.assignments = Repository(table(names["assignments"]), AssignmentRow)
        self.windows = Repository(table(names["windows"]), WindowRow)
        self.timeline = Repository(table(names["timeline"]), TimelineItem)
        self.handins = Repository(table(names["handins"]), HandinRow)
        self.evidence = Repository(table(names["evidence"]), EvidencePhoto)
        self.reports = Repository(table(names["reports"]), Narrative)
        self.commands = Repository(table(names["commands"]), CommandRow)
        self.ingest_dedupe = Repository(table(names["ingest_dedupe"]), DedupeRow)
        self.audit = Repository(table(names["audit"]), AuditRow)

    def assignment_by_id(self, assignment_id: str) -> AssignmentRow | None:
        for row in self.assignments.rows(assignment_id, index="by_id", partition="assignment_id"):
            thing = row["pk"]
            if isinstance(thing, str):
                return self.assignments.get(thing, assignment_id)
        return None


def get_tables() -> Tables:
    return Tables(load_config())


def attempt_key(attempt: int) -> str:
    return f"{attempt:08d}"
