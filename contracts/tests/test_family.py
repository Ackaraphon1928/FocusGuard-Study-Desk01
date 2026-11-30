import unittest
from itertools import product

from pydantic import ValidationError

from parentsense_contracts.family import (
    SPOT_CHECK_MEAN_SECONDS,
    AgeProfile,
    EvidencePhotoRules,
    FamilyRules,
    ReportPersona,
    SpotChecks,
    apply_persona,
    default_rules,
    is_custom,
)

A = AgeProfile
P = ReportPersona

FAMILY_JSON = """
{ "enforcement_buzzer": true, "spot_checks": "frequent", "ai_images": true,
  "evidence_photos": { "off_task": true, "posture": false },
  "age_profile": "lower_secondary", "report_persona": "asian_parent",
  "cousin_name": "Cousin Bank" }
"""


class FamilyRulesTests(unittest.TestCase):
    def test_asian_parent_preset(self) -> None:
        r = apply_persona(default_rules(A.elementary), P.asian_parent)
        self.assertIs(r.spot_checks, SpotChecks.frequent)
        self.assertTrue(r.enforcement_buzzer)
        self.assertTrue(r.ai_images)
        self.assertEqual(r.evidence_photos, EvidencePhotoRules(off_task=True, posture=True))
        self.assertIs(r.age_profile, A.elementary)
        self.assertIs(r.report_persona, P.asian_parent)

    def test_supportive_buzzer_by_age(self) -> None:
        elementary = default_rules(A.elementary)
        lower = default_rules(A.lower_secondary)
        self.assertIs(elementary.enforcement_buzzer, False)
        self.assertIs(lower.enforcement_buzzer, True)
        for r in (elementary, lower):
            self.assertEqual(r.evidence_photos, EvidencePhotoRules())
            self.assertIs(r.spot_checks, SpotChecks.normal)
            self.assertTrue(r.ai_images)
            self.assertIs(r.report_persona, P.supportive)

    def test_buzzer_table_covers_all_six_combinations(self) -> None:
        expected = {
            (P.supportive, A.elementary): False,
            (P.supportive, A.lower_secondary): True,
            (P.supportive, A.solo): False,
            (P.asian_parent, A.elementary): True,
            (P.asian_parent, A.lower_secondary): True,
            (P.asian_parent, A.solo): True,
        }
        self.assertEqual(set(expected), set(product(P, A)))
        for (persona, age), buzzer in expected.items():
            with self.subTest(persona=persona, age=age):
                r = apply_persona(default_rules(age), persona)
                self.assertIs(r.enforcement_buzzer, buzzer)
                self.assertFalse(is_custom(r))

    def test_custom_detected(self) -> None:
        r = apply_persona(default_rules(A.lower_secondary), P.asian_parent)
        self.assertFalse(is_custom(r))
        self.assertTrue(is_custom(r.model_copy(update={"spot_checks": SpotChecks.normal})))

    def test_is_custom_ignores_non_preset_fields(self) -> None:
        r = default_rules(A.elementary)
        self.assertFalse(is_custom(r.model_copy(update={"cousin_name": "Somebody"})))

    def test_apply_persona_returns_validated_instance(self) -> None:
        r = apply_persona(default_rules(A.solo), P.asian_parent)
        self.assertEqual(r, FamilyRules.model_validate(r.model_dump()))
        with self.assertRaises(ValidationError):
            r.cousin_name = "x"  # type: ignore[misc]

    def test_cousin_name_kept_and_bounded(self) -> None:
        base = default_rules(A.elementary)
        named = FamilyRules(
            enforcement_buzzer=base.enforcement_buzzer,
            age_profile=A.elementary,
            cousin_name="Cousin Bank",
        )
        self.assertEqual(apply_persona(named, P.asian_parent).cousin_name, "Cousin Bank")
        self.assertEqual(default_rules(A.elementary).cousin_name, "your cousin")
        with self.assertRaises(ValidationError):
            FamilyRules(enforcement_buzzer=False, age_profile=A.elementary, cousin_name="x" * 31)
        FamilyRules(enforcement_buzzer=False, age_profile=A.elementary, cousin_name="x" * 30)
        for bad in ("", "   ", "\t\n"):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                FamilyRules(enforcement_buzzer=False, age_profile=A.elementary, cousin_name=bad)

    def test_spot_check_means(self) -> None:
        self.assertEqual(SPOT_CHECK_MEAN_SECONDS[SpotChecks.frequent], 45.0)
        self.assertEqual(SPOT_CHECK_MEAN_SECONDS[SpotChecks.normal], 90.0)
        self.assertNotIn(SpotChecks.off, SPOT_CHECK_MEAN_SECONDS)

    def test_extra_fields_forbidden_and_strict(self) -> None:
        with self.assertRaises(ValidationError):
            EvidencePhotoRules.model_validate({"off_task": True, "extra": 1})
        with self.assertRaises(ValidationError):
            EvidencePhotoRules.model_validate({"off_task": "yes"})

    def test_spec_json_parses(self) -> None:
        r = FamilyRules.model_validate_json(FAMILY_JSON)
        self.assertIs(r.spot_checks, SpotChecks.frequent)
        self.assertIs(r.age_profile, A.lower_secondary)
        self.assertIs(r.report_persona, P.asian_parent)
        self.assertEqual(r.cousin_name, "Cousin Bank")
        self.assertEqual(r.evidence_photos, EvidencePhotoRules(off_task=True, posture=False))
        self.assertTrue(is_custom(r))


if __name__ == "__main__":
    unittest.main()
