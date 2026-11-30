from __future__ import annotations

import datetime
from collections.abc import Mapping
from typing import Any, Self, TypeVar

from attrs import define as _attrs_define

from ..models.evidence_kind import EvidenceKind

T = TypeVar("T", bound="CreateEvidenceRequest")


@_attrs_define
class CreateEvidenceRequest:
    """
    Attributes:
        assignment_id (str):
        at (datetime.datetime):
        bytes_ (int):
        evidence_id (str):
        kind (EvidenceKind):
        label (str):
    """

    assignment_id: str
    at: datetime.datetime
    bytes_: int
    evidence_id: str
    kind: EvidenceKind
    label: str

    def to_dict(self) -> dict[str, Any]:
        assignment_id = self.assignment_id

        at = self.at.isoformat()

        bytes_ = self.bytes_

        evidence_id = self.evidence_id

        kind = self.kind.value

        label = self.label

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "assignment_id": assignment_id,
                "at": at,
                "bytes": bytes_,
                "evidence_id": evidence_id,
                "kind": kind,
                "label": label,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        assignment_id = d.pop("assignment_id")

        at = datetime.datetime.fromisoformat(d.pop("at"))

        bytes_ = d.pop("bytes")

        evidence_id = d.pop("evidence_id")

        kind = EvidenceKind(d.pop("kind"))

        label = d.pop("label")

        create_evidence_request = cls(
            assignment_id=assignment_id,
            at=at,
            bytes_=bytes_,
            evidence_id=evidence_id,
            kind=kind,
            label=label,
        )

        return create_evidence_request
