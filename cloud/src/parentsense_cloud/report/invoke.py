"""Queue report generation after the source data has been persisted."""
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, cast

import boto3
from boto3.dynamodb.conditions import Attr
from botocore.exceptions import BotoCoreError, ClientError

from parentsense_cloud.common.config import CloudConfig
from parentsense_cloud.common.ddb import Tables, WindowRow

_log = logging.getLogger(__name__)
_REPORT_RETRY_SECONDS = 30


class _Lambda(Protocol):
    def invoke(self, **kwargs: Any) -> Any: ...


def _client() -> _Lambda:
    return cast(_Lambda, boto3.client('lambda'))


def invoke_report(config: CloudConfig, assignment_id: str, attempt: int) -> None:
    """Queue a report; a failure here must never block the hand-in, ingest or decision that called it."""
    if not config.report_lambda_name:
        return
    try:
        _client().invoke(FunctionName=config.report_lambda_name, InvocationType='Event',
                         Payload=json.dumps({'assignment_id': assignment_id, 'attempt': attempt}).encode())
    except Exception as exc:
        _log.warning('Report invocation failed (%s)', type(exc).__name__)


def retry_missing_report(config: CloudConfig, tables: Tables, window: WindowRow) -> None:
    now = datetime.now(UTC)
    if not config.report_lambda_name or now - window.ended_at < timedelta(seconds=_REPORT_RETRY_SECONDS):
        return

    reports = tables.reports.table
    second = int(now.timestamp())
    try:
        # Keep the retry claim separate from the narrative, so a poll can never overwrite a report.
        reports.update_item(
            Key=tables.reports.key(window.assignment_id, f"retry#{window.attempt}"),
            UpdateExpression="SET retry_after = :retry_after",
            ExpressionAttributeValues={":retry_after": second + _REPORT_RETRY_SECONDS},
            ConditionExpression=Attr("retry_after").not_exists() | Attr("retry_after").lte(second),
        )
    except reports.meta.client.exceptions.ConditionalCheckFailedException:
        return
    except (BotoCoreError, ClientError) as exc:
        _log.warning("Report retry claim failed (%s)", type(exc).__name__)
        return
    invoke_report(config, window.assignment_id, window.attempt)
