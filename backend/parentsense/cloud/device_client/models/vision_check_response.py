from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar, cast

from attrs import define as _attrs_define
from attrs import field as _attrs_field

from ..models.activity_label import ActivityLabel

T = TypeVar("T", bound="VisionCheckResponse")


@_attrs_define
class VisionCheckResponse:
    """
    Attributes:
        activity (ActivityLabel):
        confidence (float):
        evidence (None | str):
        latency_ms (int):
        material (None | str):
        model (str):
    """

    activity: ActivityLabel
    confidence: float
    evidence: None | str
    latency_ms: int
    material: None | str
    model: str
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        activity = self.activity.value

        confidence = self.confidence

        evidence: None | str
        evidence = self.evidence

        latency_ms = self.latency_ms

        material: None | str
        material = self.material

        model = self.model

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update(
            {
                "activity": activity,
                "confidence": confidence,
                "evidence": evidence,
                "latency_ms": latency_ms,
                "material": material,
                "model": model,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        activity = ActivityLabel(d.pop("activity"))

        confidence = d.pop("confidence")

        def _parse_evidence(data: object) -> None | str:
            if data is None:
                return data
            return cast(None | str, data)

        evidence = _parse_evidence(d.pop("evidence"))

        latency_ms = d.pop("latency_ms")

        def _parse_material(data: object) -> None | str:
            if data is None:
                return data
            return cast(None | str, data)

        material = _parse_material(d.pop("material"))

        model = d.pop("model")

        vision_check_response = cls(
            activity=activity,
            confidence=confidence,
            evidence=evidence,
            latency_ms=latency_ms,
            material=material,
            model=model,
        )

        vision_check_response.additional_properties = d
        return vision_check_response

    @property
    def additional_keys(self) -> list[str]:
        return list(self.additional_properties.keys())

    def __getitem__(self, key: str) -> Any:
        return self.additional_properties[key]

    def __setitem__(self, key: str, value: Any) -> None:
        self.additional_properties[key] = value

    def __delitem__(self, key: str) -> None:
        del self.additional_properties[key]

    def __contains__(self, key: str) -> bool:
        return key in self.additional_properties
