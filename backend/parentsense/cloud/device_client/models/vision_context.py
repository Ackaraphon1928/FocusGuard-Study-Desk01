from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar, cast

from attrs import define as _attrs_define

from ..models.vision_context_occupied_type_0 import VisionContextOccupiedType0
from ..models.vision_context_posture_type_0 import VisionContextPostureType0
from ..types import UNSET, Unset

if TYPE_CHECKING:
    from ..models.tier_2_context import Tier2Context


T = TypeVar("T", bound="VisionContext")


@_attrs_define
class VisionContext:
    """
    Attributes:
        accel_dyn_g (float | None | Unset):
        noise_dbfs (float | None | Unset):
        occupied (None | Unset | VisionContextOccupiedType0):
        posture (None | Unset | VisionContextPostureType0):
        temperature_c (float | None | Unset):
        tier2 (None | Tier2Context | Unset):
    """

    accel_dyn_g: float | None | Unset = UNSET
    noise_dbfs: float | None | Unset = UNSET
    occupied: None | Unset | VisionContextOccupiedType0 = UNSET
    posture: None | Unset | VisionContextPostureType0 = UNSET
    temperature_c: float | None | Unset = UNSET
    tier2: None | Tier2Context | Unset = UNSET

    def to_dict(self) -> dict[str, Any]:
        from ..models.tier_2_context import Tier2Context

        accel_dyn_g: float | None | Unset
        if isinstance(self.accel_dyn_g, Unset):
            accel_dyn_g = UNSET
        else:
            accel_dyn_g = self.accel_dyn_g

        noise_dbfs: float | None | Unset
        if isinstance(self.noise_dbfs, Unset):
            noise_dbfs = UNSET
        else:
            noise_dbfs = self.noise_dbfs

        occupied: int | None | Unset
        if isinstance(self.occupied, Unset):
            occupied = UNSET
        elif isinstance(self.occupied, VisionContextOccupiedType0):
            occupied = self.occupied.value
        else:
            occupied = self.occupied

        posture: None | str | Unset
        if isinstance(self.posture, Unset):
            posture = UNSET
        elif isinstance(self.posture, VisionContextPostureType0):
            posture = self.posture.value
        else:
            posture = self.posture

        temperature_c: float | None | Unset
        if isinstance(self.temperature_c, Unset):
            temperature_c = UNSET
        else:
            temperature_c = self.temperature_c

        tier2: dict[str, Any] | None | Unset
        if isinstance(self.tier2, Unset):
            tier2 = UNSET
        elif isinstance(self.tier2, Tier2Context):
            tier2 = self.tier2.to_dict()
        else:
            tier2 = self.tier2

        field_dict: dict[str, Any] = {}

        field_dict.update({})
        if accel_dyn_g is not UNSET:
            field_dict["accel_dyn_g"] = accel_dyn_g
        if noise_dbfs is not UNSET:
            field_dict["noise_dbfs"] = noise_dbfs
        if occupied is not UNSET:
            field_dict["occupied"] = occupied
        if posture is not UNSET:
            field_dict["posture"] = posture
        if temperature_c is not UNSET:
            field_dict["temperature_c"] = temperature_c
        if tier2 is not UNSET:
            field_dict["tier2"] = tier2

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.tier_2_context import Tier2Context

        d = dict(src_dict)

        def _parse_accel_dyn_g(data: object) -> float | None | Unset:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            return cast(float | None | Unset, data)

        accel_dyn_g = _parse_accel_dyn_g(d.pop("accel_dyn_g", UNSET))

        def _parse_noise_dbfs(data: object) -> float | None | Unset:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            return cast(float | None | Unset, data)

        noise_dbfs = _parse_noise_dbfs(d.pop("noise_dbfs", UNSET))

        def _parse_occupied(data: object) -> None | Unset | VisionContextOccupiedType0:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            try:
                if not isinstance(data, int):
                    raise TypeError()
                occupied_type_0 = VisionContextOccupiedType0(data)

                return occupied_type_0
            except (TypeError, ValueError, AttributeError, KeyError):
                pass
            return cast(None | Unset | VisionContextOccupiedType0, data)

        occupied = _parse_occupied(d.pop("occupied", UNSET))

        def _parse_posture(data: object) -> None | Unset | VisionContextPostureType0:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            try:
                if not isinstance(data, str):
                    raise TypeError()
                posture_type_0 = VisionContextPostureType0(data)

                return posture_type_0
            except (TypeError, ValueError, AttributeError, KeyError):
                pass
            return cast(None | Unset | VisionContextPostureType0, data)

        posture = _parse_posture(d.pop("posture", UNSET))

        def _parse_temperature_c(data: object) -> float | None | Unset:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            return cast(float | None | Unset, data)

        temperature_c = _parse_temperature_c(d.pop("temperature_c", UNSET))

        def _parse_tier2(data: object) -> None | Tier2Context | Unset:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            try:
                if not isinstance(data, dict):
                    raise TypeError()
                tier2_type_0 = Tier2Context.from_dict(data)

                return tier2_type_0
            except (TypeError, ValueError, AttributeError, KeyError):
                pass
            return cast(None | Tier2Context | Unset, data)

        tier2 = _parse_tier2(d.pop("tier2", UNSET))

        vision_context = cls(
            accel_dyn_g=accel_dyn_g,
            noise_dbfs=noise_dbfs,
            occupied=occupied,
            posture=posture,
            temperature_c=temperature_c,
            tier2=tier2,
        )

        return vision_context
