from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar

from attrs import define as _attrs_define

from ..models.check_trigger import CheckTrigger

if TYPE_CHECKING:
    from ..models.vision_context import VisionContext


T = TypeVar("T", bound="VisionCheckRequest")


@_attrs_define
class VisionCheckRequest:
    """
    Attributes:
        assignment_id (str):
        check_id (str):
        context (VisionContext):
        image_jpeg_b64 (str):
        trigger (CheckTrigger):
    """

    assignment_id: str
    check_id: str
    context: VisionContext
    image_jpeg_b64: str
    trigger: CheckTrigger

    def to_dict(self) -> dict[str, Any]:
        assignment_id = self.assignment_id

        check_id = self.check_id

        context = self.context.to_dict()

        image_jpeg_b64 = self.image_jpeg_b64

        trigger = self.trigger.value

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "assignment_id": assignment_id,
                "check_id": check_id,
                "context": context,
                "image_jpeg_b64": image_jpeg_b64,
                "trigger": trigger,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.vision_context import VisionContext

        d = dict(src_dict)
        assignment_id = d.pop("assignment_id")

        check_id = d.pop("check_id")

        context = VisionContext.from_dict(d.pop("context"))

        image_jpeg_b64 = d.pop("image_jpeg_b64")

        trigger = CheckTrigger(d.pop("trigger"))

        vision_check_request = cls(
            assignment_id=assignment_id,
            check_id=check_id,
            context=context,
            image_jpeg_b64=image_jpeg_b64,
            trigger=trigger,
        )

        return vision_check_request
