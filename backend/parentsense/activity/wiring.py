"""Build the tier-3 vision client from the edge settings (spec v3 section 9.2, the device API)."""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Callable
from datetime import datetime

from ...config import ParentSenseCloudConfig
from ..cloud.credentials import IotCredentials, device_api
from .client import VisionClient

__all__ = ["vision_client_from_env"]

_log = logging.getLogger(__name__)
_REGION = re.compile(r"\.execute-api\.([a-z0-9-]+)\.amazonaws\.com")


def vision_client_from_env(config: ParentSenseCloudConfig, now: Callable[[], datetime]) -> VisionClient | None:
    """A client for ``POST /v1/devices/{thingId}/vision-check``, or ``None`` when the desk has no
    device API settings (tier 3 is then unavailable and checks end ``UNCLEAR/ai_unavailable``)."""
    url = os.getenv("PARENTSENSE_DEVICE_API_URL", "").strip()
    credentials_endpoint = os.getenv("PARENTSENSE_CREDENTIALS_ENDPOINT", "").strip()
    role_alias = os.getenv("PARENTSENSE_ROLE_ALIAS", "").strip()
    if not (url and credentials_endpoint and role_alias):
        _log.warning(
            "activity checks have no cloud vision: set PARENTSENSE_DEVICE_API_URL, "
            "PARENTSENSE_CREDENTIALS_ENDPOINT and PARENTSENSE_ROLE_ALIAS",
        )
        return None
    try:
        credentials = IotCredentials(credentials_endpoint, role_alias, config.thing_id, config.cert_dir)
        match = _REGION.search(url)
        api = device_api(url, credentials, region=match.group(1) if match else None, now=now)
    except ValueError as exc:
        _log.warning("activity checks have no cloud vision: %s", exc)
        return None
    return VisionClient(api, config.thing_id)
