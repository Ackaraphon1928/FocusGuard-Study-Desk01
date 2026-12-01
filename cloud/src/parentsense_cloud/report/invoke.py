"""Queue report generation after the source data has been persisted."""
import json
from typing import Any, Protocol, cast

import boto3

from parentsense_cloud.common.config import CloudConfig


class _Lambda(Protocol):
    def invoke(self, **kwargs: Any) -> Any: ...


def invoke_report(config: CloudConfig, assignment_id: str, attempt: int) -> None:
    if not config.report_lambda_name:
        return
    client = cast(_Lambda, boto3.client('lambda'))
    client.invoke(FunctionName=config.report_lambda_name, InvocationType='Event',
                  Payload=json.dumps({'assignment_id': assignment_id, 'attempt': attempt}).encode())
