"""When a run of local detections counts as "a phone in hand" (the tier-1/2 hint of spec v3 section 5.3).

UNMEASURED: every default below is a conservative guess, not a calibrated value. The adapter's own
``phone_threshold`` (about 0.0665) was tuned on five positive images with no false-positive
measurement, and nothing here has been benchmarked on the Pi or on negative clips (hands near the face, a
pen, a calculator, a remote). They are settings so they can be tuned once such a measurement exists.
A hint from this rule never becomes a ledger entry or an evidence photo by itself: the activity
service escalates it to the cloud check (``parentsense/activity/service.py``).

Pure Python on purpose: the rule is tested in CI, which has neither OpenCV nor onnxruntime.
"""

from __future__ import annotations

import math
import os
from collections.abc import Sequence
from dataclasses import dataclass

__all__ = ["PhoneEvidenceConfig", "phone_in_hand_agreement"]

_MAX_WINDOW = 20


@dataclass(frozen=True)
class PhoneEvidenceConfig:
    """Settings of the phone-in-hand signal; samples arrive about every 0.5 s."""

    min_score: float = 0.20  # floor on the heuristic phone score; the adapter's tuned threshold is a lower bound
    window: int = 6  # samples read, about 3 s: only a full window counts
    min_hits: int = 5  # hits needed inside the window; the latest two must both be hits

    def __post_init__(self) -> None:
        if not math.isfinite(self.min_score) or not 0.0 < self.min_score <= 1.0:
            raise ValueError("DESK_PHONE_IN_HAND_MIN_SCORE must be in (0, 1]")
        if not 2 <= self.window <= _MAX_WINDOW:
            raise ValueError(f"DESK_PHONE_AGREEMENT_WINDOW must be 2 to {_MAX_WINDOW}")
        if not 2 <= self.min_hits <= self.window:
            raise ValueError("DESK_PHONE_AGREEMENT_MIN_HITS must be 2 or more and at most the window")

    @classmethod
    def from_env(cls) -> PhoneEvidenceConfig:
        defaults = cls()

        def read(name: str, default: float) -> str:
            return os.getenv(name, "").strip() or str(default)

        try:
            return cls(
                min_score=float(read("DESK_PHONE_IN_HAND_MIN_SCORE", defaults.min_score)),
                window=int(read("DESK_PHONE_AGREEMENT_WINDOW", defaults.window)),
                min_hits=int(read("DESK_PHONE_AGREEMENT_MIN_HITS", defaults.min_hits)),
            )
        except ValueError as exc:
            raise ValueError(f"invalid desk phone evidence setting: {exc}") from exc


def phone_in_hand_agreement(hits: Sequence[bool], config: PhoneEvidenceConfig) -> float | None:
    """The fraction of hits in the last full window, or None when the evidence is not enough.

    Needs a full window, at least ``min_hits`` hits in it, and the latest two samples both hits, so a
    single detection, or a run that has already stopped, never counts. The fraction is a sample
    agreement, not a calibrated confidence.
    """
    if len(hits) < config.window:
        return None
    recent = hits[-config.window:]
    count = sum(recent)
    if count < config.min_hits or not (recent[-1] and recent[-2]):
        return None
    return count / config.window
