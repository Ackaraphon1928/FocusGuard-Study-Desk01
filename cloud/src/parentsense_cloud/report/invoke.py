"""Queue report generation after the source data has been persisted."""
import json
import logging
from typing import Any, Protocol, cast

import boto3

from parentsense_cloud.common.config import CloudConfig

_log = logging.getLogger(__name__)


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
