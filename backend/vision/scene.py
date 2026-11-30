"""Optional local image evidence for the shared camera worker."""
from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from .phone import PhoneDetector, ensure_phone_model
from .posture import PostureClassifier
from .records import PoseFrame
from .torso import TorsoDetector, ensure_torso_model


logger = logging.getLogger("focusguard.vision")
PHONE_INTERVAL_MS = 350


class SceneInference:
    def __init__(self) -> None:
        self.phone: PhoneDetector | None = None
        self.torso: TorsoDetector | None = None
        object_model: Path | None = None
        try:
            object_model = ensure_phone_model()
            self.phone = PhoneDetector(object_model)
        except FileNotFoundError:
            pass
        except Exception:
            logger.warning("Could not start local phone detection", exc_info=True)
        try:
            self.torso = TorsoDetector(ensure_torso_model(), object_model)
        except FileNotFoundError:
            pass
        except Exception:
            logger.warning("Could not start local torso detection", exc_info=True)
        self.reset()

    def reset(self) -> None:
        self.phone_at: float | None = None
        self.phone_score: float | None = None

    def detect(self, frame: PoseFrame, rgb: NDArray[np.uint8], classifier: PostureClassifier) -> None:
        timestamp = frame["timestampMs"]
        if self.phone is not None and (self.phone_at is None or timestamp <= self.phone_at
                                       or timestamp - self.phone_at >= PHONE_INTERVAL_MS):
            self.phone_at = timestamp
            try:
                self.phone_score = self.phone.detect(rgb)
            except Exception:
                logger.warning("Local phone detection failed for this frame", exc_info=True)
                self.phone_score = None
        if self.phone_score is not None:
            frame["phoneConfidence"] = self.phone_score
        if self.torso is not None and (classifier.wants_torso(frame)
                                       or (self.phone_score is not None and not frame["landmarks"])):
            try:
                frame["torso"] = self.torso.detect(rgb, classifier.torso_anchor())
            except Exception:
                logger.warning("Local torso detection failed for this frame", exc_info=True)

    def close(self) -> None:
        try:
            if self.phone is not None:
                self.phone.close()
        finally:
            if self.torso is not None:
                self.torso.close()
