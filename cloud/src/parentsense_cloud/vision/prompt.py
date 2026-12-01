"""What the vision model is told. It sees one whole camera frame (head included) and nothing else.

Owner decision (2026-12-02): the device sends the whole frame, downscaled, not a below-the-shoulders
crop, because the camera faces the student and the crop showed mostly torso. The prompt therefore
uses head and gaze direction together with the hands, but still asks for the activity only: it never
identifies or describes the person.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from parentsense_cloud.device.views import VisionContext

SYSTEM_PROMPT = """\
You classify what a student is doing at a desk from one photo taken by a camera in front of them. \
It shows their head, upper body, hands and the front of the desk. Use the direction of the head and \
gaze together with what the hands and desk show. Return one structured classification.

Labels:
- WRITING: looking down at paper or a notebook with a pen or pencil in hand.
- READING: looking down at a book or paper, with no writing.
- SCREEN_WORK: looking at a laptop, monitor or keyboard that is in use.
- PHONE_IN_USE: a phone or tablet held or being looked at.
- HEAD_DOWN: the head resting on the desk or on folded arms.
- OTHER: eating, toys, a game controller, drawing unrelated to schoolwork.
- UNCLEAR: neither the head direction nor the hands show the activity.

Rules:
- Describe only the activity, from the head direction, hands and desk. Never identify, name or \
describe who the person is or what they look like.
- If the photo is dark, blurred or empty, or neither the head direction nor the hands show the \
activity, answer UNCLEAR with a low confidence.
- Do not guess: UNCLEAR is better than a wrong label.
- confidence is your own certainty from 0 to 1.
- material is a short noun phrase for what is on the desk (at most 60 characters), if any.
- evidence is one plain sentence of what you see (at most 200 characters), about the activity only.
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
    return "Classify the photo. Sensor hints: " + (", ".join(hints) if hints else "none") + "."
