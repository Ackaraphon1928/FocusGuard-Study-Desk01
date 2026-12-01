"""``POST /v1/devices/{thingId}/vision-check``: classify one camera photo within a daily budget.

Behind API Gateway IAM auth: the device role only allows ``execute-api:Invoke`` on its own
``/v1/devices/<ThingName>/*`` path, so a request for another ``thingId`` never reaches this code.
The photo is decoded in memory, sent to Gemini and dropped. Request-body logging stays off,
and the metadata log line carries only ids, the outcome and the latency.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import time
from datetime import UTC, date, datetime
from typing import Any, cast

from pydantic import BaseModel, ValidationError

from parentsense_cloud.common.config import load_config
from parentsense_cloud.common.ddb import get_tables
from parentsense_cloud.common.gemini import GeminiUnavailable, MODEL, generate
from parentsense_cloud.device.views import VisionCheckRequest, VisionCheckResponse
from parentsense_cloud.vision.budget import daily_budget, reserve
from parentsense_cloud.vision.prompt import Answer, SYSTEM_PROMPT, UNCLEAR, user_text
from parentsense_contracts.activity import ActivityLabel

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)  # Lambda leaves the root logger at WARNING, which would drop the metadata line
MAX_JPEG_BYTES = 1_000_000


def utc_today() -> date:
    return datetime.now(UTC).date()


def _reply(status: int, body: BaseModel | dict[str, Any] | None = None) -> dict[str, Any]:
    payload = body.model_dump_json() if isinstance(body, BaseModel) else json.dumps(body or {})
    return {"statusCode": status, "headers": {"content-type": "application/json"}, "body": payload}


def _event_body(event: dict[str, Any]) -> str | None:
    body = event.get("body")
    if not isinstance(body, str):
        return None
    if event.get("isBase64Encoded") is True:
        try:
            return base64.b64decode(body, validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError):
            return None
    return body


def _jpeg(encoded: str) -> bytes | None:
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        return None
    return data if data.startswith(b"\xff\xd8") and len(data) <= MAX_JPEG_BYTES else None


def _log(thing: str, request: VisionCheckRequest | None, started: float, outcome: str, model: str = "") -> None:
    logger.info(
        "vision-check thing=%s check=%s trigger=%s tier=3 model=%s outcome=%s latency_ms=%d",
        thing, request.check_id if request else "-", request.trigger.value if request else "-", model, outcome,
        round((time.monotonic() - started) * 1000),
    )


def handler(event: dict[str, Any], context: object) -> dict[str, Any]:
    started = time.monotonic()
    params = event.get("pathParameters")
    thing = cast("dict[str, Any]", params).get("thingId") if isinstance(params, dict) else None
    if not isinstance(thing, str) or not thing:
        return _reply(403)

    raw = _event_body(event)
    try:
        request = VisionCheckRequest.model_validate_json(raw if raw is not None else "")
    except ValidationError as exc:
        # The errors name fields and rules only: ``include_input`` would echo the image.
        detail = [{"loc": list(err["loc"]), "msg": err["msg"]} for err in exc.errors(include_input=False, include_url=False)]
        _log(thing, None, started, "invalid")
        return _reply(422, {"detail": detail})

    config = load_config()
    tables = get_tables()
    device = tables.devices.get(thing)
    if device is None or device.household_id is None or device.family is None or not device.family.ai_images:
        _log(thing, request, started, "forbidden")
        return _reply(403)

    jpeg = _jpeg(request.image_jpeg_b64)
    if jpeg is None:
        _log(thing, request, started, "invalid_image")
        return _reply(422, {"detail": "image_jpeg_b64 must be a base64 JPEG of at most 1 MB"})

    if not reserve(tables.devices.table, thing, utc_today(), daily_budget()):
        _log(thing, request, started, "budget_exhausted")
        return _reply(429)

    model = MODEL if config.gemini_project else ""
    try:
        answer = generate(
            config, system_prompt=SYSTEM_PROMPT, context=user_text(request.context), images=[jpeg],
            schema=Answer, timeout=12,
        ) or UNCLEAR
    except GeminiUnavailable:
        answer = UNCLEAR
    del jpeg
    response = VisionCheckResponse(
        activity=ActivityLabel(answer.activity), confidence=answer.confidence,
        material=answer.material[:60] if answer.material is not None else None,
        evidence=answer.evidence[:200] if answer.evidence is not None else None,
        model=model,
        latency_ms=round((time.monotonic() - started) * 1000),
    )
    _log(thing, request, started, response.activity.value, model)
    return _reply(200, response)
