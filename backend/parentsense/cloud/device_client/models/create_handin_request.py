from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar, cast

from attrs import define as _attrs_define

from ..models.handin_method import HandinMethod
from ..types import UNSET, Unset

if TYPE_CHECKING:
    from ..models.handin_file import HandinFile


T = TypeVar("T", bound="CreateHandinRequest")


@_attrs_define
class CreateHandinRequest:
    """
    Attributes:
        assignment_id (str):
        files (list[HandinFile]):
        method (HandinMethod):
        link (None | str | Unset):
        note (None | str | Unset):
    """

    assignment_id: str
    files: list[HandinFile]
    method: HandinMethod
    link: None | str | Unset = UNSET
    note: None | str | Unset = UNSET

    def to_dict(self) -> dict[str, Any]:
        assignment_id = self.assignment_id

        files = []
        for files_item_data in self.files:
            files_item = files_item_data.to_dict()
            files.append(files_item)

        method = self.method.value

        link: None | str | Unset
        if isinstance(self.link, Unset):
            link = UNSET
        else:
            link = self.link

        note: None | str | Unset
        if isinstance(self.note, Unset):
            note = UNSET
        else:
            note = self.note

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "assignment_id": assignment_id,
                "files": files,
                "method": method,
            }
        )
        if link is not UNSET:
            field_dict["link"] = link
        if note is not UNSET:
            field_dict["note"] = note

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.handin_file import HandinFile

        d = dict(src_dict)
        assignment_id = d.pop("assignment_id")

        files = []
        _files = d.pop("files")
        for files_item_data in _files:
            files_item = HandinFile.from_dict(files_item_data)

            files.append(files_item)

        method = HandinMethod(d.pop("method"))

        def _parse_link(data: object) -> None | str | Unset:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            return cast(None | str | Unset, data)

        link = _parse_link(d.pop("link", UNSET))

        def _parse_note(data: object) -> None | str | Unset:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            return cast(None | str | Unset, data)

        note = _parse_note(d.pop("note", UNSET))

        create_handin_request = cls(
            assignment_id=assignment_id,
            files=files,
            method=method,
            link=link,
            note=note,
        )

        return create_handin_request
