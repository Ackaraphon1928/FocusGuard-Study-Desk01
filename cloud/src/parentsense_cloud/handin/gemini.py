"""Check a photo hand-in with Gemini using the Lambda's federated identity."""

import base64
import json
import logging
from functools import lru_cache
from typing import Any, cast

from google.auth.aws import Credentials
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import AuthorizedSession
from requests import Response
from requests.exceptions import RequestException

from parentsense_cloud.common.config import CloudConfig
from parentsense_cloud.handin.prompt import Answer, SYSTEM_PROMPT, UNCLEAR, UNAVAILABLE

logger = logging.getLogger(__name__)
_MODEL = "gemini-3.1-flash-lite"


@lru_cache(maxsize=1)
def _session(credential_config: str) -> AuthorizedSession:
    credentials = Credentials.from_info(  # pyright: ignore[reportUnknownMemberType]
        json.loads(credential_config), scopes=["https://www.googleapis.com/auth/cloud-platform"],
    )
    return AuthorizedSession(credentials, refresh_timeout=8)


def check(config: CloudConfig, pages: list[bytes], context: str) -> Answer:
    url = (
        f"https://aiplatform.googleapis.com/v1/projects/{config.handin_gemini_project}"
        f"/locations/global/publishers/google/models/{_MODEL}:generateContent"
    )
    parts: list[dict[str, object]] = [{"text": context}]
    for page in pages:
        parts.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(page).decode("ascii")}})

    try:
        response = cast(Response, _session(config.handin_gemini_credentials).request("POST", url, json={  # pyright: ignore[reportUnknownMemberType]
            "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseJsonSchema": Answer.model_json_schema(),
                "temperature": 0,
                "maxOutputTokens": 512,
                "thinkingConfig": {"thinkingLevel": "MINIMAL"},
            },
        }, timeout=25, max_allowed_time=45))
    except (GoogleAuthError, RequestException, ValueError) as exc:
        logger.warning("Gemini hand-in request failed (%s)", type(exc).__name__)
        return UNAVAILABLE

    if not response.ok:
        logger.warning("Gemini hand-in returned HTTP %d", response.status_code)
        return UNAVAILABLE
    try:
        payload = cast(dict[str, Any], response.json())
        candidate = payload["candidates"][0]
        if candidate["finishReason"] == "STOP":
            output = cast(list[dict[str, Any]], candidate["content"]["parts"])
            text = "".join(part.get("text", "") for part in output if not part.get("thought"))
            return Answer.model_validate_json(text)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        pass
    return UNCLEAR
