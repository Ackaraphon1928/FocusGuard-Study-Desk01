"""Family rules and persona presets (spec v3 sections 7.3 and 8.2)."""

from __future__ import annotations

from enum import StrEnum
from types import MappingProxyType
from typing import NamedTuple

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SpotChecks(StrEnum):
    off = "off"
    normal = "normal"
    frequent = "frequent"


class ReportPersona(StrEnum):
    supportive = "supportive"
    asian_parent = "asian_parent"


class AgeProfile(StrEnum):
    elementary = "elementary"
    lower_secondary = "lower_secondary"
    solo = "solo"


SPOT_CHECK_MEAN_SECONDS = MappingProxyType(
    {
        SpotChecks.normal: 90.0,
        SpotChecks.frequent: 45.0,
    }
)


class EvidencePhotoRules(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    off_task: bool = False
    posture: bool = False


class FamilyRules(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    enforcement_buzzer: bool
    spot_checks: SpotChecks = SpotChecks.normal
    ai_images: bool = True
    evidence_photos: EvidencePhotoRules = EvidencePhotoRules()
    age_profile: AgeProfile
    report_persona: ReportPersona = ReportPersona.supportive
    cousin_name: str = Field(default="your cousin", min_length=1, max_length=30)

    @field_validator("cousin_name")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("cousin_name must not be blank")
        return value


class _PersonaPreset(NamedTuple):
    spot_checks: SpotChecks
    ai_images: bool
    evidence_photos: EvidencePhotoRules


_PRESETS = MappingProxyType(
    {
        ReportPersona.supportive: _PersonaPreset(
            spot_checks=SpotChecks.normal,
            ai_images=True,
            evidence_photos=EvidencePhotoRules(off_task=False, posture=False),
        ),
        ReportPersona.asian_parent: _PersonaPreset(
            spot_checks=SpotChecks.frequent,
            ai_images=True,
            evidence_photos=EvidencePhotoRules(off_task=True, posture=True),
        ),
    }
)

# Spec 7.3 gives supportive elementary off / lower secondary on and is silent on
# solo; solo is a Later feature and self-time buzzer defaults off.
_BUZZER = MappingProxyType(
    {
        (ReportPersona.supportive, AgeProfile.elementary): False,
        (ReportPersona.supportive, AgeProfile.lower_secondary): True,
        (ReportPersona.supportive, AgeProfile.solo): False,
        (ReportPersona.asian_parent, AgeProfile.elementary): True,
        (ReportPersona.asian_parent, AgeProfile.lower_secondary): True,
        (ReportPersona.asian_parent, AgeProfile.solo): True,
    }
)


def default_rules(age_profile: AgeProfile) -> FamilyRules:
    """The Supportive preset for ``age_profile``."""
    preset = _PRESETS[ReportPersona.supportive]
    return FamilyRules(
        enforcement_buzzer=_BUZZER[(ReportPersona.supportive, age_profile)],
        spot_checks=preset.spot_checks,
        ai_images=preset.ai_images,
        evidence_photos=preset.evidence_photos,
        age_profile=age_profile,
        report_persona=ReportPersona.supportive,
    )


def apply_persona(rules: FamilyRules, persona: ReportPersona) -> FamilyRules:
    """Copy of ``rules`` with the preset fields of ``persona``; keeps age and cousin."""
    preset = _PRESETS[persona]
    return FamilyRules(
        enforcement_buzzer=_BUZZER[(persona, rules.age_profile)],
        spot_checks=preset.spot_checks,
        ai_images=preset.ai_images,
        evidence_photos=preset.evidence_photos,
        age_profile=rules.age_profile,
        report_persona=persona,
        cousin_name=rules.cousin_name,
    )


def is_custom(rules: FamilyRules) -> bool:
    """True when a preset field differs from the preset of ``rules.report_persona``."""
    preset = apply_persona(rules, rules.report_persona)
    return (
        rules.spot_checks != preset.spot_checks
        or rules.enforcement_buzzer != preset.enforcement_buzzer
        or rules.ai_images != preset.ai_images
        or rules.evidence_photos != preset.evidence_photos
    )
