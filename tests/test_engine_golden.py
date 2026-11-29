"""The engine's public behaviour must match the pinned golden scenario run."""

import json
import unittest

from tests.engine_golden import FIXTURE, run_script


class EngineGoldenTests(unittest.TestCase):
    maxDiff = None

    def test_engine_behaviour_matches_golden(self) -> None:
        with FIXTURE.open(encoding="utf8") as handle:
            expected = json.load(handle)
        with self.assertLogs("focusguard.engine", "INFO"):  # keep the run's event log out of the test output
            actual = run_script()
        self.assertEqual(len(actual), len(expected))
        for got, want in zip(actual, expected):
            # Compare phase by phase so a failure names the first drifting phase.
            self.assertEqual(got, want, f"phase {want['phase']!r} drifted")
        self.assertEqual(actual, expected)

    def test_run_is_deterministic(self) -> None:
        with self.assertLogs("focusguard.engine", "INFO"):
            first, second = run_script(), run_script()
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
