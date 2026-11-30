"""The phone-in-hand evidence rule: pure Python, so it runs in CI without OpenCV or onnxruntime."""

import unittest
from unittest.mock import patch

from backend.vision.desk_phone import PhoneEvidenceConfig, phone_in_hand_agreement


class AgreementRuleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = PhoneEvidenceConfig()

    def test_defaults_are_stricter_than_the_old_two_of_three_rule(self) -> None:
        self.assertGreater(self.config.window, 3)
        self.assertGreater(self.config.min_hits, 2)
        self.assertGreater(self.config.min_score, 0.0665)  # the adapter's own tuned threshold

    def test_two_of_three_no_longer_counts(self) -> None:
        self.assertIsNone(phone_in_hand_agreement([False, True, True], self.config))
        self.assertIsNone(phone_in_hand_agreement([True, True, False, True, True], self.config))

    def test_a_single_hit_never_counts(self) -> None:
        self.assertIsNone(phone_in_hand_agreement([False] * 5 + [True], self.config))

    def test_needs_a_full_window(self) -> None:
        self.assertIsNone(phone_in_hand_agreement([True] * (self.config.window - 1), self.config))

    def test_full_agreement_counts_as_a_fraction(self) -> None:
        full = [True] * self.config.window
        self.assertEqual(phone_in_hand_agreement(full, self.config), 1.0)
        one_miss = [True, False] + [True] * (self.config.window - 2)
        self.assertEqual(
            phone_in_hand_agreement(one_miss, self.config), (self.config.window - 1) / self.config.window,
        )

    def test_the_latest_two_samples_must_both_hit(self) -> None:
        window = self.config.window
        self.assertIsNone(phone_in_hand_agreement([True] * (window - 1) + [False], self.config))
        self.assertIsNone(phone_in_hand_agreement([True] * (window - 2) + [False, True], self.config))

    def test_only_the_last_window_samples_are_read(self) -> None:
        samples = [False] * 4 + [True] * self.config.window
        self.assertEqual(phone_in_hand_agreement(samples, self.config), 1.0)


class ConfigTests(unittest.TestCase):
    def test_environment_overrides_the_defaults(self) -> None:
        env = {
            "DESK_PHONE_IN_HAND_MIN_SCORE": "0.3", "DESK_PHONE_AGREEMENT_WINDOW": "4",
            "DESK_PHONE_AGREEMENT_MIN_HITS": "3",
        }
        with patch.dict("os.environ", env):
            self.assertEqual(PhoneEvidenceConfig.from_env(), PhoneEvidenceConfig(0.3, 4, 3))

    def test_empty_environment_gives_the_defaults(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(PhoneEvidenceConfig.from_env(), PhoneEvidenceConfig())

    def test_invalid_values_are_rejected(self) -> None:
        for bad in ({"DESK_PHONE_AGREEMENT_WINDOW": "1"}, {"DESK_PHONE_AGREEMENT_MIN_HITS": "99"},
                    {"DESK_PHONE_IN_HAND_MIN_SCORE": "0"}, {"DESK_PHONE_IN_HAND_MIN_SCORE": "nan"},
                    {"DESK_PHONE_AGREEMENT_WINDOW": "six"}):
            with self.subTest(bad), patch.dict("os.environ", bad), self.assertRaises(ValueError):
                PhoneEvidenceConfig.from_env()


if __name__ == "__main__":
    unittest.main()
