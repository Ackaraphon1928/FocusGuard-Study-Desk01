"""Request a forced report_handin tool result without logging the model payload."""

from typing import Any, cast

from pydantic import ValidationError

from parentsense_cloud.handin.prompt import Answer, SYSTEM_PROMPT, UNCLEAR
from parentsense_cloud.vision.bedrock import BedrockRuntimeClient

TOOL = "report_handin"


def check(client: BedrockRuntimeClient, model: str, pages: list[bytes], context: str) -> Answer:
    content: list[dict[str, object]] = [{"text": context}]
    content.extend({"image": {"format": "jpeg", "source": {"bytes": page}}} for page in pages)
    response = client.converse(
        modelId=model,
        system=[{"text": SYSTEM_PROMPT}],
        messages=[{"role": "user", "content": content}],
        toolConfig={
            "tools": [{"toolSpec": {
                "name": TOOL, "description": "Report how complete the submitted homework looks.",
                "inputSchema": {"json": Answer.model_json_schema()},
            }}],
            "toolChoice": {"tool": {"name": TOOL}},
        },
        inferenceConfig={"temperature": 0, "maxTokens": 400},
    )
    try:
        blocks = cast("list[dict[str, Any]]", response["output"]["message"]["content"])
        tool = next(block["toolUse"] for block in blocks if block.get("toolUse", {}).get("name") == TOOL)
        return Answer.model_validate(tool["input"])
    except (ValidationError, StopIteration, KeyError, AttributeError, TypeError):
        return UNCLEAR
