"""The engine's public behaviour must match the pinned golden scenario run."""

import json
import logging
import unittest

from tests.engine_golden import FIXTURE, run_script


class EngineGoldenTests(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        # Keep the run's event log out of the test output without depending on
        # which module (and logger name) emits it.
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def test_engine_behaviour_matches_golden(self) -> None:
        with FIXTURE.open(encoding="utf8") as handle:
            expected = json.load(handle)
        actual = run_script()
        self.assertEqual([record["phase"] for record in actual], [record["phase"] for record in expected])
        for got, want in zip(actual, expected):
            # Compare phase by phase so a failure names the first drifting phase.
            self.assertEqual(got, want, f"phase {want['phase']!r} drifted")

    def test_run_is_deterministic(self) -> None:
        self.assertEqual(run_script(), run_script())


if __name__ == "__main__":
    unittest.main()
