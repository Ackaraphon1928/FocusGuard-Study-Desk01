import json
from typing import TYPE_CHECKING, Annotated, Literal, cast

import boto3
from fastapi import Depends
from pydantic import BaseModel

from parentsense_cloud.common.config import CloudConfig, load_config
from parentsense_contracts.shadow import (
    AssignmentsDesired,
    AssignmentsReported,
    SettingsDesired,
    SettingsReported,
)


if TYPE_CHECKING:
    from mypy_boto3_iot_data.client import IoTDataPlaneClient


class ShadowState(BaseModel):
    desired: dict[str, object] | None = None
    reported: dict[str, object] | None = None


class ShadowDocument(BaseModel):
    state: ShadowState
    version: int | None = None


class ShadowConflict(Exception):
    pass


class Shadows:
    def __init__(self, config: CloudConfig) -> None:
        endpoint = config.iot_data_endpoint
        if endpoint and "://" not in endpoint:
            endpoint = f"https://{endpoint}"
        self.client = cast("IoTDataPlaneClient", boto3.client("iot-data", endpoint_url=endpoint or None))

    def _get(self, thing: str, name: Literal["settings", "assignments"]) -> ShadowDocument:
        try:
            response = self.client.get_thing_shadow(thingName=thing, shadowName=name)
        except self.client.exceptions.ResourceNotFoundException:
            return ShadowDocument(state=ShadowState())
        with response["payload"] as payload:
            return ShadowDocument.model_validate_json(payload.read())

    def _put(
        self, thing: str, name: Literal["settings", "assignments"],
        desired: dict[str, object], version: int | None,
    ) -> None:
        payload: dict[str, object] = {"state": {"desired": desired}}
        if version is not None:
            payload["version"] = version
        try:
            response = self.client.update_thing_shadow(
                thingName=thing, shadowName=name, payload=json.dumps(payload, ensure_ascii=False).encode(),
            )
        except self.client.exceptions.ConflictException as exc:
            raise ShadowConflict() from exc
        response["payload"].close()

    def get_settings(self, thing: str) -> tuple[SettingsDesired | None, SettingsReported | None]:
        state = self._get(thing, "settings").state
        return (
            _parse(SettingsDesired, state.desired),
            _parse(SettingsReported, state.reported),
        )

    def put_settings_desired(self, thing: str, doc: SettingsDesired) -> None:
        previous = self._get(thing, "settings")
        desired = _parse(SettingsDesired, previous.state.desired)
        if desired is not None and doc.config_version != desired.config_version + 1:
            if doc == desired:
                return
            raise ShadowConflict()
        self._put(thing, "settings", doc.model_dump(mode="json", exclude_unset=True), previous.version)

    def get_assignments(
        self, thing: str,
    ) -> tuple[AssignmentsDesired | None, AssignmentsReported | None]:
        state = self._get(thing, "assignments").state
        return _parse(AssignmentsDesired, state.desired), _parse(AssignmentsReported, state.reported)

    def put_assignments_desired(self, thing: str, doc: AssignmentsDesired) -> None:
        previous = self._get(thing, "assignments")
        old = _parse(AssignmentsDesired, previous.state.desired)
        if old is not None and doc.version != old.version + 1:
            raise ShadowConflict()
        desired: dict[str, object] = doc.model_dump(mode="json")
        decisions: dict[str, object] = {key: obj.model_dump(mode="json") for key, obj in doc.decisions.items()}
        if old is not None:
            decisions.update(dict.fromkeys(old.decisions.keys() - doc.decisions.keys()))
        desired["decisions"] = decisions
        self._put(thing, "assignments", desired, previous.version)


def _parse[M: BaseModel](model: type[M], raw: dict[str, object] | None) -> M | None:
    return model.model_validate_json(json.dumps(raw)) if raw else None


def get_shadows() -> Shadows:
    return Shadows(load_config())


ShadowStore = Annotated[Shadows, Depends(get_shadows)]
