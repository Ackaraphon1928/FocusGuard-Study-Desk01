"""The daily vision-check budget of one desk, kept on its ``devices`` row with atomic updates."""

from __future__ import annotations

import os
from datetime import date
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mypy_boto3_dynamodb.service_resource import Table

DEFAULT_DAILY_BUDGET = 150


def daily_budget() -> int:
    """Checks per device per UTC day (``VISION_DAILY_BUDGET``, default 150)."""
    try:
        return max(0, int(os.environ.get("VISION_DAILY_BUDGET", DEFAULT_DAILY_BUDGET)))
    except ValueError:
        return DEFAULT_DAILY_BUDGET


def reserve(table: Table, thing_id: str, today: date, budget: int) -> bool:
    """Take one check from today's budget; ``False`` when it is used up.

    Two conditional updates, each atomic: count up while today's count is under the budget, or start
    today's count at one when the row still holds an earlier day (or none). A request racing the day
    change retries once, so concurrent checks never exceed the budget.
    """
    if budget < 1:
        return False
    key = {"pk": thing_id}
    day = today.isoformat()
    failed = table.meta.client.exceptions.ConditionalCheckFailedException
    for _ in range(3):
        try:
            table.update_item(
                Key=key, UpdateExpression="SET vision_count = vision_count + :one",
                ConditionExpression="vision_day = :today AND vision_count < :budget",
                ExpressionAttributeValues={":one": 1, ":today": day, ":budget": budget},
            )
            return True
        except failed:
            pass
        try:
            table.update_item(
                Key=key, UpdateExpression="SET vision_day = :today, vision_count = :one",
                ConditionExpression="attribute_exists(pk) AND (attribute_not_exists(vision_day) OR vision_day <> :today)",
                ExpressionAttributeValues={":one": 1, ":today": day},
            )
            return True
        except failed:
            pass
    return False
