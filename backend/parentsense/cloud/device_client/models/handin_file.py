from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar

from attrs import define as _attrs_define

T = TypeVar("T", bound="HandinFile")


@_attrs_define
class HandinFile:
    """
    Attributes:
        bytes_ (int):
        content_type (str):
        name (str):
    """

    bytes_: int
    content_type: str
    name: str

    def to_dict(self) -> dict[str, Any]:
        bytes_ = self.bytes_

        content_type = self.content_type

        name = self.name

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "bytes": bytes_,
                "content_type": content_type,
                "name": name,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        bytes_ = d.pop("bytes")

        content_type = d.pop("content_type")

        name = d.pop("name")

        handin_file = cls(
            bytes_=bytes_,
            content_type=content_type,
            name=name,
        )

        return handin_file
