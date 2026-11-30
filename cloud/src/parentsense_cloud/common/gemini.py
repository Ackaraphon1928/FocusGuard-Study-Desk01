"""Request a structured Gemini result using the Lambda's federated identity."""

import base64
import json
import logging
from functools import lru_cache
from typing import Any, TypeVar, cast

from google.auth.aws import Credentials
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import AuthorizedSession
from pydantic import BaseModel
from requests import Response
from requests.exceptions import RequestException

from parentsense_cloud.common.config import CloudConfig

logger = logging.getLogger(__name__)
MODEL = "gemini-3.1-flash-lite"
_Answer = TypeVar("_Answer", bound=BaseModel)


class GeminiUnavailable(RuntimeError):
    """The model is unconfigured or the request could not complete."""


@lru_cache(maxsize=1)
def _session(credential_config: str) -> AuthorizedSession:
    credentials = Credentials.from_info(  # pyright: ignore[reportUnknownMemberType]
        json.loads(credential_config), scopes=["https://www.googleapis.com/auth/cloud-platform"],
    )
    return AuthorizedSession(credentials, refresh_timeout=8)


def generate(
    config: CloudConfig,
    *,
    system_prompt: str,
    context: str,
    images: list[bytes],
    schema: type[_Answer],
    timeout: int,
) -> _Answer | None:
    if not config.gemini_project or not config.gemini_credentials:
        raise GeminiUnavailable("Gemini is not configured")
    url = (
        f"https://aiplatform.googleapis.com/v1/projects/{config.gemini_project}"
        f"/locations/global/publishers/google/models/{MODEL}:generateContent"
    )
    parts: list[dict[str, object]] = [{"text": context}]
    for image in images:
        parts.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(image).decode("ascii")}})
    try:
        session = _session(config.gemini_credentials)
        response = cast(Response, session.request("POST", url, json={  # pyright: ignore[reportUnknownMemberType]
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseJsonSchema": schema.model_json_schema(),
                "temperature": 0,
                "maxOutputTokens": 512,
                "thinkingConfig": {"thinkingLevel": "MINIMAL"},
            },
        }, timeout=timeout, max_allowed_time=timeout + 10))
    except (GoogleAuthError, RequestException, ValueError) as exc:
        logger.warning("Gemini request failed (%s)", type(exc).__name__)
        raise GeminiUnavailable("Gemini request failed") from None

    if not response.ok:
        logger.warning("Gemini returned HTTP %d", response.status_code)
        raise GeminiUnavailable("Gemini returned a non-success status")
    try:
        payload = cast(dict[str, Any], response.json())
        candidate = payload["candidates"][0]
        if candidate["finishReason"] == "STOP":
            output = cast(list[dict[str, Any]], candidate["content"]["parts"])
            text = "".join(part.get("text", "") for part in output if not part.get("thought"))
            return schema.model_validate_json(text)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        pass
    return None
