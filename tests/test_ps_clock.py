"""``FixedClock`` and ``TimedatectlClock``: is the Pi's wall clock trustworthy?"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from backend.parentsense.clock import FixedClock, TimedatectlClock, clock_from_env


class Clocks(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.no_timesync = Path(tmp.name) / "absent"  # a host without systemd-timesyncd

    def test_fixed(self) -> None:
        self.assertTrue(FixedClock(True).synced())
        clock = FixedClock(False)
        self.assertFalse(clock.synced())
        clock.set(True)
        self.assertTrue(clock.synced())

    def test_env_assume_synced(self) -> None:
        for value in ("true", "1", "yes", "TRUE"):
            with mock.patch.dict(os.environ, {"PARENTSENSE_ASSUME_CLOCK_SYNCED": value}):
                clock = clock_from_env()
                self.assertIsInstance(clock, FixedClock)
                self.assertTrue(clock.synced())

    def test_env_default_is_timedatectl(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PARENTSENSE_ASSUME_CLOCK_SYNCED", None)
            self.assertIsInstance(clock_from_env(), TimedatectlClock)
        with mock.patch.dict(os.environ, {"PARENTSENSE_ASSUME_CLOCK_SYNCED": "no"}):
            self.assertIsInstance(clock_from_env(), TimedatectlClock)

    def run_result(self, stdout: str) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=[], returncode=0, stdout=stdout, stderr="")

    def test_timedatectl_yes_and_no(self) -> None:
        with mock.patch("backend.parentsense.clock.subprocess.run", return_value=self.run_result("yes\n")) as run:
            self.assertTrue(TimedatectlClock(self.no_timesync).synced())
            self.assertEqual(
                run.call_args.args[0], ["timedatectl", "show", "-p", "NTPSynchronized", "--value"]
            )
            self.assertEqual(run.call_args.kwargs["timeout"], 2)
        with mock.patch("backend.parentsense.clock.subprocess.run", return_value=self.run_result("no\n")):
            self.assertFalse(TimedatectlClock(self.no_timesync).synced())

    def test_timedatectl_errors_mean_unsynced(self) -> None:
        for error in (FileNotFoundError(), subprocess.TimeoutExpired("timedatectl", 2), OSError("x")):
            with mock.patch("backend.parentsense.clock.subprocess.run", side_effect=error):
                self.assertFalse(TimedatectlClock(self.no_timesync).synced())

    def test_timedatectl_caches_for_30_seconds(self) -> None:
        with (
            mock.patch("backend.parentsense.clock.time.monotonic") as monotonic,
            mock.patch(
                "backend.parentsense.clock.subprocess.run", return_value=self.run_result("yes\n")
            ) as run,
        ):
            clock = TimedatectlClock(self.no_timesync)
            monotonic.return_value = 100.0
            self.assertTrue(clock.synced())
            monotonic.return_value = 129.0
            self.assertTrue(clock.synced())
            self.assertEqual(run.call_count, 1)
            monotonic.return_value = 131.0
            run.return_value = self.run_result("no\n")
            self.assertFalse(clock.synced())
            self.assertEqual(run.call_count, 2)

    def test_timesyncd_marker_means_synced_without_asking_timedatectl(self) -> None:
        timesync = Path(self.no_timesync.parent) / "timesync"
        timesync.mkdir()
        (timesync / "synchronized").touch()
        with mock.patch("backend.parentsense.clock.subprocess.run", side_effect=AssertionError("asked")):
            self.assertTrue(TimedatectlClock(timesync).synced())

    def test_timesyncd_running_but_not_yet_synchronised_is_unsynced(self) -> None:
        timesync = Path(self.no_timesync.parent) / "timesync"
        timesync.mkdir()
        with mock.patch(
            "backend.parentsense.clock.subprocess.run", return_value=self.run_result("yes\n")
        ) as run:
            self.assertFalse(TimedatectlClock(timesync).synced())
        run.assert_not_called()

    def test_without_timesyncd_timedatectl_is_asked(self) -> None:
        with mock.patch("backend.parentsense.clock.subprocess.run", return_value=self.run_result("yes\n")) as run:
            self.assertTrue(TimedatectlClock(self.no_timesync).synced())
        run.assert_called_once()

    def test_timedatectl_failure_is_logged_at_debug(self) -> None:
        with (
            mock.patch("backend.parentsense.clock.subprocess.run", side_effect=FileNotFoundError("timedatectl")),
            self.assertLogs("backend.parentsense.clock", "DEBUG") as logs,
        ):
            self.assertFalse(TimedatectlClock(self.no_timesync).synced())
        self.assertIn("timedatectl", logs.output[0])


if __name__ == "__main__":
    unittest.main()
