import json
import logging
import re
from datetime import UTC, datetime

from boto3.dynamodb.conditions import Attr
from pydantic import BaseModel, Field, ValidationError

from parentsense_cloud.common.ddb import DeviceRow, PairingCodeRow, get_tables
from parentsense_contracts.shadow import ReportedPairing

logger = logging.getLogger(__name__)


class PairingEvent(BaseModel):
    thing_id: str = Field(pattern=r"^[a-zA-Z0-9:_-]{1,128}$")
    pairing: ReportedPairing


def handler(event: dict[str, object], context: object) -> None:
    try:
        report = PairingEvent.model_validate_json(json.dumps(event))
    except (ValidationError, TypeError, ValueError):
        logger.info("pairing rejected: invalid event")
        return
    thing = report.thing_id
    if not re.fullmatch(r"[0-9a-f]{64}", report.pairing.code_hash):
        logger.info("pairing rejected: invalid hash; thing=%s", thing)
        return
    expires = int(report.pairing.expires_at.timestamp())
    if expires <= datetime.now(UTC).timestamp():
        logger.info("pairing rejected: expired; thing=%s", thing)
        return

    tables = get_tables()
    tables.devices.put(DeviceRow(thing_id=thing), thing, condition=Attr("pk").not_exists())
    device = tables.devices.get(thing)
    if device is not None and (device.household_id is None or device.pairing_pending):
        tables.pairing_codes.put(PairingCodeRow(thing_id=thing, expires_at=expires), report.pairing.code_hash)
        logger.info("pairing code registered; thing=%s", thing)
