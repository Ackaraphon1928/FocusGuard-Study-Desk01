from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar

from attrs import define as _attrs_define

T = TypeVar("T", bound="Tier2Context")


@_attrs_define
class Tier2Context:
    """
    Attributes:
        score (float):
        top (str):
    """

    score: float
    top: str

    def to_dict(self) -> dict[str, Any]:
        score = self.score

        top = self.top

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "score": score,
                "top": top,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        score = d.pop("score")

        top = d.pop("top")

        tier_2_context = cls(
            score=score,
            top=top,
        )

        return tier_2_context
