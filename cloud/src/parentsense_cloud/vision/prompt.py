"""What the vision model is told. It sees one below-the-shoulders desk crop and nothing else."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from parentsense_cloud.device.views import VisionContext

SYSTEM_PROMPT = """\
You classify what a student is doing at a desk from one photo of the desk surface and hands, \
taken below the shoulders. Return one structured classification.

Labels:
- WRITING: a pen or pencil on paper, a notebook or a worksheet.
- READING: a book or paper being read.
- SCREEN_WORK: a laptop, monitor or keyboard in use.
- PHONE_IN_USE: a phone or tablet held or looked at.
- HEAD_DOWN: the head resting on the desk or on folded arms.
- OTHER: eating, toys, a game controller, drawing unrelated to schoolwork.
- UNCLEAR: you cannot tell.

Rules:
- Describe only what is visible on the desk and in the hands. Never identify, name or describe the person.
- If the photo is dark, blurred, empty or ambiguous, answer UNCLEAR with a low confidence.
- Do not guess: UNCLEAR is better than a wrong label.
- confidence is your own certainty from 0 to 1.
- material is a short noun phrase for what is on the desk (at most 60 characters), if any.
- evidence is one plain sentence of what you see (at most 200 characters).
- Sensor hints in the message may be wrong; the photo decides.
"""


class Answer(BaseModel):
    model_config = ConfigDict(strict=True)

    activity: Literal["WRITING", "READING", "SCREEN_WORK", "PHONE_IN_USE", "HEAD_DOWN", "OTHER", "UNCLEAR"]
    confidence: float = Field(ge=0, le=1)
    material: str | None = None
    evidence: str | None = None


UNCLEAR = Answer(activity="UNCLEAR", confidence=0)


def user_text(context: VisionContext) -> str:
    """The sensor hints as one short line; unknown readings are left out, never shown as zero."""
    hints: list[str] = []
    if context.posture is not None:
        hints.append(f"posture {context.posture}")
    if context.occupied is not None:
        hints.append("seat occupied" if context.occupied == 1 else "seat empty")
    if context.noise_dbfs is not None:
        hints.append(f"noise {context.noise_dbfs:.0f} dBFS")
    if context.tier2 is not None:
        hints.append(f"on-device detector saw '{context.tier2.top}' ({context.tier2.score:.2f})")
    return "Classify the desk photo. Sensor hints: " + (", ".join(hints) if hints else "none") + "."
