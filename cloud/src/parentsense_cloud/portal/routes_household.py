from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Annotated, cast
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import boto3
from boto3.dynamodb.conditions import Attr
from boto3.dynamodb.types import TypeSerializer
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from parentsense_cloud.common.auth import CurrentUser, Database, HouseholdAccess
from parentsense_cloud.common.ddb import Repository, model_item
from parentsense_cloud.common.errors import NotFoundError
from parentsense_cloud.common.iot import ShadowConflict, Shadows, get_shadows
from parentsense_cloud.portal.views import (
    CreateHouseholdRequest,
    CreateStudentRequest,
    DeviceRef,
    Household,
    Me,
    PairDeviceRequest,
    Student,
)
from parentsense_contracts.family import AgeProfile, default_rules
from parentsense_contracts.shadow import SettingsDesired

if TYPE_CHECKING:
    from mypy_boto3_dynamodb.client import DynamoDBClient
    from mypy_boto3_dynamodb.type_defs import AttributeValueTypeDef, TableAttributeValueTypeDef

router = APIRouter()
ShadowStore = Annotated[Shadows, Depends(get_shadows)]


@router.get("/v1/me", operation_id="getMe")
def get_me(user: CurrentUser, tables: Database) -> Me:
    households: list[Household] = []
    for row in tables.memberships.rows(user):
        household_id = row["sk"]
        if not isinstance(household_id, str):
            continue
        household = tables.households.get(household_id)
        if household is None:
            continue
        devices = tables.devices.query(household_id, index="by_household", partition="household_id")
        household.devices = [
            DeviceRef(thing_id=device.thing_id, student_id=device.student_id)
            for device in devices
            if device.household_id == household_id and device.student_id is not None and not device.pairing_pending
        ]
        households.append(household)
    return Me(user_id=user, households=households)


def _serialize(item: dict[str, TableAttributeValueTypeDef]) -> dict[str, AttributeValueTypeDef]:
    serializer = TypeSerializer()
    return {
        key: cast("AttributeValueTypeDef", serializer.serialize(value))
        for key, value in item.items()
    }


@router.post("/v1/households", operation_id="createHousehold")
def create_household(body: CreateHouseholdRequest, user: CurrentUser, tables: Database) -> Household:
    try:
        ZoneInfo(body.timezone)
    except (ValueError, ZoneInfoNotFoundError):
        raise HTTPException(422, "Choose a valid timezone") from None
    name = body.name.strip()
    if not name:
        raise HTTPException(422, "Enter a household name")
    household = Household(household_id=str(uuid4()), name=name, timezone=body.timezone)
    item = model_item(household)
    item["pk"] = household.household_id
    client = cast("DynamoDBClient", boto3.client("dynamodb"))
    client.transact_write_items(TransactItems=[
        {"Put": {"TableName": tables.households.table.name, "Item": _serialize(item)}},
        {"Put": {
            "TableName": tables.memberships.table.name,
            "Item": _serialize({"pk": user, "sk": household.household_id, "role": "guardian"}),
        }},
    ])
    return household


@router.get("/v1/households/{householdId}/students", operation_id="listStudents")
def list_students(householdId: str, household: HouseholdAccess, tables: Database) -> list[Student]:
    return tables.students.query(household.household_id)


@router.post("/v1/households/{householdId}/students", operation_id="createStudent")
def create_student(
    householdId: str, body: CreateStudentRequest, household: HouseholdAccess, tables: Database,
) -> Student:
    name = body.display_name.strip()
    if not name:
        raise HTTPException(422, "Enter a student name")
    student = Student(
        household_id=household.household_id,
        student_id=str(uuid4()),
        display_name=name,
        grade=body.grade,
        age_profile=AgeProfile.elementary if body.grade.startswith("P") else AgeProfile.lower_secondary,
    )
    tables.students.put(student, household.household_id, student.student_id)
    return student


class PairingFailures(BaseModel):
    failures: list[int]


def _check_pairing_limit(tables: Database, household_id: str, now: datetime, *, failed: bool) -> None:
    records = Repository(tables.audit.table, PairingFailures)
    key = "pairing#failures"
    cutoff = int((now - timedelta(minutes=10)).timestamp() * 1000)
    while True:
        record = records.get(household_id, key)
        existing = record.failures if record else []
        recent = [at for at in existing if at > cutoff]
        if len(recent) >= 5:
            raise HTTPException(429, "Too many tries. Wait 10 minutes.")
        if not failed:
            return
        condition = Attr("pk").not_exists() if record is None else Attr("failures").eq(existing)
        recent.append(int(now.timestamp() * 1000))
        if records.put(PairingFailures(failures=recent), household_id, key, condition=condition):
            return


@router.post("/v1/households/{householdId}/devices/pair", operation_id="pairDevice")
def pair_device(
    householdId: str, body: PairDeviceRequest, household: HouseholdAccess,
    tables: Database, shadows: ShadowStore,
) -> DeviceRef:
    household_id = household.household_id
    student = tables.students.get(household_id, body.student_id)
    if student is None:
        raise NotFoundError()
    now = datetime.now(UTC)
    _check_pairing_limit(tables, household_id, now, failed=False)
    code = "".join(body.code.upper().replace("-", "").split())
    code_hash = hashlib.sha256(code.encode()).hexdigest()
    pair = tables.pairing_codes.get(code_hash)
    if pair is None or pair.expires_at <= now.timestamp():
        _check_pairing_limit(tables, household_id, now, failed=True)
        raise NotFoundError("No desk with that code")

    thing = pair.thing_id
    device = tables.devices.get(thing)
    if device is None:
        raise NotFoundError("No desk with that code")
    family = default_rules(student.age_profile)
    table = tables.devices.table
    try:
        # A failed Shadow write leaves ownership reserved so the same guardian can retry.
        table.update_item(
            Key={"pk": thing},
            UpdateExpression=(
                "SET household_id = :home, student_id = :student, #family = :family, pairing_pending = :pending"
            ),
            ExpressionAttributeNames={"#family": "family"},
            ExpressionAttributeValues={
                ":home": household_id, ":student": student.student_id,
                ":family": model_item(family), ":pending": True,
            },
            ConditionExpression=Attr("pk").exists() & (
                Attr("household_id").not_exists()
                | (
                    Attr("household_id").eq(household_id)
                    & Attr("student_id").eq(student.student_id)
                    & Attr("pairing_pending").eq(True)
                )
            ),
        )
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        raise HTTPException(409, "This desk is already paired") from None

    try:
        shadows.put_settings_desired(thing, SettingsDesired(
            household_id=household_id, student_id=student.student_id, family=family, config_version=1,
        ))
    except ShadowConflict:
        raise HTTPException(409, "The desk settings changed. Try again.") from None
    table.update_item(Key={"pk": thing}, UpdateExpression="REMOVE pairing_pending")
    tables.pairing_codes.table.delete_item(Key={"pk": code_hash})
    return DeviceRef(thing_id=thing, student_id=student.student_id)
