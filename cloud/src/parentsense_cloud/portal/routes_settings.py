from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from parentsense_cloud.common.auth import Database, DeviceAccess
from parentsense_cloud.common.ddb import DeviceRow, model_item
from parentsense_cloud.common.errors import NotFoundError
from parentsense_cloud.common.iot import ShadowConflict, ShadowStore
from parentsense_cloud.portal.views import SettingsView, UpdateSettingsRequest
from parentsense_contracts.family import FamilyRules, apply_persona, is_custom
from parentsense_contracts.shadow import SettingsDesired, SettingsReported

router = APIRouter()


def _rules(device: DeviceRow, desired: SettingsDesired | None) -> FamilyRules:
    rules = desired.family if desired and desired.family is not None else device.family
    if rules is None:
        raise NotFoundError()
    return rules


def _view(rules: FamilyRules, desired: SettingsDesired | None, reported: SettingsReported | None) -> SettingsView:
    applied = desired is not None and reported is not None and desired.config_version == reported.config_version
    return SettingsView(rules=rules, custom=is_custom(rules), sync="applied" if applied else "waiting_for_desk")


@router.get("/v1/devices/{thingId}/settings", operation_id="getSettings")
def get_settings(thingId: str, device: DeviceAccess, shadows: ShadowStore) -> SettingsView:
    desired, reported = shadows.get_settings(thingId)
    return _view(_rules(device, desired), desired, reported)


@router.patch("/v1/devices/{thingId}/settings", operation_id="updateSettings")
def update_settings(
    thingId: str, device: DeviceAccess, body: UpdateSettingsRequest, tables: Database, shadows: ShadowStore,
) -> SettingsView:
    desired, reported = shadows.get_settings(thingId)
    rules = _rules(device, desired)
    if body.report_persona is not None and body.report_persona != rules.report_persona:
        rules = apply_persona(rules, body.report_persona)
    changes = body.model_dump(exclude_unset=True)
    if body.evidence_photos is not None:
        changes["evidence_photos"] = rules.evidence_photos.model_dump() | body.evidence_photos.model_dump(
            exclude_unset=True,
        )
    try:
        rules = FamilyRules.model_validate(rules.model_dump() | changes)
    except ValidationError:
        raise HTTPException(422, "Check the family rules.") from None
    new = SettingsDesired(
        household_id=device.household_id, student_id=device.student_id, family=rules,
        config_version=(desired.config_version if desired else 0) + 1,
    )
    try:
        shadows.put_settings_desired(thingId, new)
    except ShadowConflict:
        raise HTTPException(409, "The desk settings changed. Try again.") from None

    table = tables.devices.table
    # Keep older writes from replacing the family rules after a newer Shadow update.
    try:
        table.update_item(
            Key={"pk": thingId},
            UpdateExpression="SET #family = :family, family_version = :version",
            ConditionExpression="attribute_not_exists(family_version) OR family_version < :version",
            ExpressionAttributeNames={"#family": "family"},
            ExpressionAttributeValues={":family": model_item(rules), ":version": new.config_version},
        )
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        pass
    return _view(rules, new, reported)
