"""Ask a Bedrock vision model what one desk crop shows, through a forced JSON tool call.

Only the Converse API's ``report_activity`` tool is allowed, at temperature 0. Anything that is not a
valid tool call (prose, a label outside the enum, a missing field, a Bedrock error) is ``UNCLEAR``;
nothing here raises. The image is held in memory for the call and is never logged or stored.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any, Literal, Protocol, cast

import boto3
from botocore.config import Config
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from parentsense_cloud.device.views import VisionContext
from parentsense_cloud.vision.prompt import SYSTEM_PROMPT, user_text
from parentsense_contracts.activity import ActivityLabel


class BedrockRuntimeClient(Protocol):
    """The slice of the ``bedrock-runtime`` client used here (boto3 ships no static types for it)."""

    def converse(self, **kwargs: Any) -> dict[str, Any]: ...

__all__ = ["Answer", "classify", "TOOL_NAME"]

logger = logging.getLogger(__name__)
# botocore logs request parameters (the image) at DEBUG: keep request bodies out of every log.
logging.getLogger("botocore").setLevel(logging.WARNING)

TOOL_NAME = "report_activity"
MATERIAL_MAX = 60
EVIDENCE_MAX = 200
TOOL_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "activity": {"type": "string", "enum": [label.value for label in ActivityLabel]},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "material": {"type": "string", "maxLength": MATERIAL_MAX},
        "evidence": {"type": "string", "maxLength": EVIDENCE_MAX},
    },
    "required": ["activity", "confidence"],
}


class Answer(BaseModel):
    activity: ActivityLabel
    confidence: float
    material: str | None = None
    evidence: str | None = None


class _ToolInput(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    activity: Literal["WRITING", "READING", "SCREEN_WORK", "PHONE_IN_USE", "HEAD_DOWN", "OTHER", "UNCLEAR"]
    confidence: float = Field(ge=0, le=1)
    material: str | None = None
    evidence: str | None = None


UNCLEAR = Answer(activity=ActivityLabel.UNCLEAR, confidence=0.0)


@lru_cache(maxsize=2)
def bedrock_runtime(region: str) -> BedrockRuntimeClient:
    client_config = Config(connect_timeout=3, read_timeout=12, retries={"max_attempts": 1})
    return cast(BedrockRuntimeClient, boto3.client("bedrock-runtime", region_name=region, config=client_config))


def _clip(value: str | None, limit: int) -> str | None:
    return None if value is None else value[:limit]


def _tool_uses(response: dict[str, Any]) -> list[dict[str, Any]]:
    """The ``toolUse`` blocks of a Converse response, tolerating any other shape."""
    output = response.get("output")
    message = cast("dict[str, Any]", output).get("message") if isinstance(output, dict) else None
    content = cast("dict[str, Any]", message).get("content") if isinstance(message, dict) else None
    blocks = cast("list[object]", content) if isinstance(content, list) else []
    uses = (cast("dict[str, Any]", block).get("toolUse") for block in blocks if isinstance(block, dict))
    return [cast("dict[str, Any]", use) for use in uses if isinstance(use, dict)]


def classify(client: BedrockRuntimeClient, model_id: str, jpeg: bytes, context: VisionContext) -> Answer:
    """The model's verdict on ``jpeg``; ``UNCLEAR`` for any failure."""
    try:
        response = client.converse(
            modelId=model_id,
            system=[{"text": SYSTEM_PROMPT}],
            messages=[{"role": "user", "content": [
                {"text": user_text(context)},
                {"image": {"format": "jpeg", "source": {"bytes": jpeg}}},
            ]}],
            toolConfig={
                "tools": [{"toolSpec": {
                    "name": TOOL_NAME, "description": "Report what the student is doing at the desk.",
                    "inputSchema": {"json": TOOL_SCHEMA},
                }}],
                "toolChoice": {"tool": {"name": TOOL_NAME}},
            },
            inferenceConfig={"temperature": 0, "maxTokens": 400},
        )
    except Exception as exc:  # throttling, access denied, a missing model id, a timeout: all UNCLEAR
        logger.warning("bedrock call failed: %s", type(exc).__name__)
        return UNCLEAR
    for tool in _tool_uses(response):
        if tool.get("name") != TOOL_NAME:
            continue
        try:
            parsed = _ToolInput.model_validate(tool.get("input"))
        except ValidationError:
            logger.warning("bedrock tool input rejected")
            return UNCLEAR
        return Answer(
            activity=ActivityLabel(parsed.activity), confidence=parsed.confidence,
            material=_clip(parsed.material, MATERIAL_MAX), evidence=_clip(parsed.evidence, EVIDENCE_MAX),
        )
    logger.warning("bedrock answered without the tool")
    return UNCLEAR
