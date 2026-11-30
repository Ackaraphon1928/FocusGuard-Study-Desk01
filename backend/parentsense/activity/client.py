"""Tier 3: send one desk crop to the vision-check API and turn the answer into a verdict.

Every failure becomes an ``UNCLEAR`` verdict with a reason, within ``timeout_s`` for the whole call.
The crop is held only as the request body of one call: this module never logs it, names it in an
exception, or writes it anywhere, and logs only the check id, the outcome and the latency.
"""

from __future__ import annotations

import base64
import logging
import threading
import time
from datetime import datetime
from http import HTTPStatus
from typing import Literal

import httpx
from parentsense_contracts.activity import ActivityLabel, CheckTrigger, Verdict
from parentsense_contracts.ledger import UnverifiedReason

from ...models import SensorSnapshot
from ..cloud.device_client import AuthenticatedClient
from ..cloud.device_client.api.default import vision_check
from ..cloud.device_client.models import CheckTrigger as ApiTrigger
from ..cloud.device_client.models import VisionCheckRequest, VisionCheckResponse
from ..cloud.device_client.models.vision_context import VisionContext
from ..cloud.device_client.models.vision_context_occupied_type_0 import VisionContextOccupiedType0
from ..cloud.device_client.models.vision_context_posture_type_0 import VisionContextPostureType0
from ..cloud.device_client.types import UNSET
from .constants import TIER3_CONFIDENCE, VISION_TIMEOUT_SECONDS
from .scheduler import CheckRequest

__all__ = ["VisionClient", "unclear", "vision_context"]

_log = logging.getLogger(__name__)
_EVIDENCE_MAX = 200


def unclear(
    req: CheckRequest, reason: UnverifiedReason, captured_at: datetime, *,
    tier: Literal[1, 2, 3] = 3, confidence: float = 0.0,
) -> Verdict:
    """An abstaining verdict: ``UNCLEAR`` with the reason the ledger will show."""
    return Verdict(
        check_id=req.check_id, label=ActivityLabel.UNCLEAR, confidence=confidence, tier=tier,
        trigger=req.trigger, captured_at=captured_at, cmd_id=req.cmd_id, reason=reason,
    )


def vision_context(sensors: SensorSnapshot) -> VisionContext:
    """The §9.2 ``context`` object: derived readings only, absent where the desk has no reading."""
    occupied = sensors["occupied"]
    return VisionContext(
        posture=VisionContextPostureType0(sensors["posture"]),
        occupied=UNSET if occupied is None else VisionContextOccupiedType0(occupied),
        accel_dyn_g=sensors["accel_dyn_g"], noise_dbfs=sensors["noise_dbfs"],
        temperature_c=sensors["temperature_c"],
    )


class VisionClient:
    def __init__(
        self, api: AuthenticatedClient, thing_id: str, *, timeout_s: float = VISION_TIMEOUT_SECONDS,
    ) -> None:
        self._api = api.with_timeout(httpx.Timeout(timeout_s))
        self._thing_id = thing_id
        self._timeout_s = timeout_s

    def check(
        self, crop: bytes, req: CheckRequest, context: VisionContext, assignment_id: str,
        *, captured_at: datetime | None = None,
    ) -> Verdict:
        """Ask the cloud what the crop shows; never raises, never takes longer than ``timeout_s``.

        ``captured_at`` is when the frame was taken (default: when the check opened).
        """
        captured = captured_at or req.due_at
        started = time.monotonic()
        outcome: list[Verdict] = []

        def run() -> None:
            outcome.append(self._call(crop, req, context, assignment_id, captured))

        worker = threading.Thread(target=run, name="parentsense-vision-call", daemon=True)
        worker.start()
        worker.join(self._timeout_s)
        verdict = outcome[0] if outcome else unclear(req, UnverifiedReason.ai_unavailable, captured)
        _log.info(
            "vision check %s trigger=%s outcome=%s latency_ms=%d", req.check_id, req.trigger,
            verdict.reason or verdict.label, round((time.monotonic() - started) * 1000),
        )
        return verdict

    def _call(
        self, crop: bytes, req: CheckRequest, context: VisionContext, assignment_id: str, captured: datetime,
    ) -> Verdict:
        try:
            response = vision_check.sync_detailed(
                self._thing_id, client=self._api,
                body=VisionCheckRequest(
                    assignment_id=assignment_id, check_id=req.check_id, context=context,
                    image_jpeg_b64=base64.b64encode(crop).decode("ascii"), trigger=ApiTrigger(req.trigger.value),
                ),
            )
        except Exception as exc:  # timeouts, DNS, TLS, credentials, an undocumented status: all one outcome
            _log.info("vision check %s failed: %s", req.check_id, type(exc).__name__)
            return unclear(req, UnverifiedReason.ai_unavailable, captured)
        status = response.status_code
        if status == HTTPStatus.TOO_MANY_REQUESTS:
            return unclear(req, UnverifiedReason.budget_exhausted, captured)
        parsed = response.parsed
        if status != HTTPStatus.OK or not isinstance(parsed, VisionCheckResponse):
            return unclear(req, UnverifiedReason.ai_unavailable, captured)  # 403, 422 or anything else
        return self._verdict(parsed, req, captured)

    @staticmethod
    def _verdict(answer: VisionCheckResponse, req: CheckRequest, captured: datetime) -> Verdict:
        label = ActivityLabel(answer.activity.value)
        if label is ActivityLabel.UNCLEAR or answer.confidence < TIER3_CONFIDENCE:
            return unclear(req, UnverifiedReason.unclear, captured, confidence=answer.confidence)
        return Verdict(
            check_id=req.check_id, label=label, confidence=answer.confidence, tier=3,
            trigger=CheckTrigger(req.trigger.value), captured_at=captured, cmd_id=req.cmd_id,
            material=answer.material, evidence=None if answer.evidence is None else answer.evidence[:_EVIDENCE_MAX],
        )
