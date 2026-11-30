from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar

from attrs import define as _attrs_define
from attrs import field as _attrs_field

if TYPE_CHECKING:
    from ..models.handin_upload import HandinUpload


T = TypeVar("T", bound="CreateHandinResponse")


@_attrs_define
class CreateHandinResponse:
    """
    Attributes:
        handin_id (str):
        uploads (list[HandinUpload]):
    """

    handin_id: str
    uploads: list[HandinUpload]
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        handin_id = self.handin_id

        uploads = []
        for uploads_item_data in self.uploads:
            uploads_item = uploads_item_data.to_dict()
            uploads.append(uploads_item)

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update(
            {
                "handin_id": handin_id,
                "uploads": uploads,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.handin_upload import HandinUpload

        d = dict(src_dict)
        handin_id = d.pop("handin_id")

        uploads = []
        _uploads = d.pop("uploads")
        for uploads_item_data in _uploads:
            uploads_item = HandinUpload.from_dict(uploads_item_data)

            uploads.append(uploads_item)

        create_handin_response = cls(
            handin_id=handin_id,
            uploads=uploads,
        )

        create_handin_response.additional_properties = d
        return create_handin_response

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
