"""Shared strict pydantic base and JSON alias for the backend."""

from typing import ClassVar

from pydantic import BaseModel, ConfigDict

# A decoded JSON object as it crosses a wire boundary, before validation narrows it.
JsonObject = dict[str, object]


class StrictModel(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(
        extra="forbid", strict=True, frozen=True
    )
