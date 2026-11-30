"""``ParentSenseRuntime`` on its own: restart behaviour, mode and preview upkeep, shutdown, fixture."""

import logging
import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

from backend.engine import FocusGuardEngine
from backend.parentsense.clock import FixedClock
from backend.parentsense.runtime import ParentSenseRuntime
from backend.parentsense.store import AssignmentStore
from backend.storage import Store
from parentsense_contracts.assignment import AssignmentState
from parentsense_contracts.ledger import LedgerCategory
from tests.test_ps_ledger import make_input
from tests.test_ps_lifecycle import T0, make

FIXTURE = Path(__file__).parent / "fixtures" / "assignments_demo.json"
T0_EPOCH = T0.timestamp()


def utc(second: float) -> datetime:
    return datetime.fromtimestamp(second, UTC)


class RuntimeCase(unittest.IsolatedAsyncioTestCase):
    mode = "hardware"
    dev = True
    fixture = ""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "ps.db"
        self.wall = T0_EPOCH + 60
        for patcher in (
            patch("backend.parentsense.runtime.time.time", side_effect=lambda: self.wall),
            patch.dict(os.environ, {"PARENTSENSE_ASSIGNMENTS_FIXTURE": self.fixture}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.runtimes: list[ParentSenseRuntime] = []

    def runtime(self, mode: str | None = None, **overrides: object) -> ParentSenseRuntime:
        store = Store(":memory:")
        self.addCleanup(store.close)
        engine = FocusGuardEngine(store, mode=mode or self.mode, now=self.wall)
        self.engine = engine

        async def switch(target: str) -> None:
            engine.set_mode(target, self.wall)

        self.real_switch = switch
        self.switch = AsyncMock(side_effect=switch)
        self.preview_off = AsyncMock()
        kwargs: dict[str, object] = {
            "db_path": self.path, "engine": engine, "store": store, "clock": FixedClock(True),
            "dev": self.dev, "switch_mode": self.switch, "preview_off": self.preview_off,
        }
        ps = ParentSenseRuntime(**{**kwargs, **overrides})  # pyright: ignore[reportArgumentType]
        self.addCleanup(self.close_quietly, ps)
        self.runtimes.append(ps)
        return ps

    @staticmethod
    def close_quietly(ps: ParentSenseRuntime) -> None:
        try:
            ps.close()
        except Exception:
            pass

    async def running(self, mode: str | None = None) -> ParentSenseRuntime:
        """A runtime with the assignment ACTIVE and a few seconds fed."""
        ps = self.runtime(mode)
        ps.store.upsert(make())
        ps.manager.start("a1", utc(self.wall))
        for _ in range(3):
            self.wall += 1
            await ps.tick(utc(self.wall))
        return ps

    def restart(self, ps: ParentSenseRuntime, mode: str | None = None, **overrides: object) -> ParentSenseRuntime:
        ps.close()
        return self.runtime(mode, **overrides)


class PhoneHintReadsTheRawDesk(RuntimeCase):
    """The once-a-second phone-hint read must not latch an evidence frame (only a check's worker may)."""

    async def test_the_tick_reads_the_raw_desk_while_a_check_reads_the_latching_one(self) -> None:
        from dataclasses import replace

        import numpy as np

        from backend.vision.contract import PosturePrediction
        from backend.vision.service import DeskFrame

        prediction = PosturePrediction("GOOD", 0.9, True, 1, None, None, False, "test")
        frame = DeskFrame(np.zeros((8, 8, 3), np.uint8), prediction, 0.0, 90.0)
        frame = replace(frame, phone_in_hand_agreement=1.0)
        ps = self.runtime(desk=lambda: frame)
        observer = ps._evidence_observer  # pyright: ignore[reportPrivateUsage]
        activity = ps.activity
        self.assertEqual(activity._desk, observer.check_frame)  # pyright: ignore[reportPrivateUsage]
        self.assertNotEqual(activity._hint_desk, observer.check_frame)  # pyright: ignore[reportPrivateUsage]
        self.assertIs(activity._hint_desk(), frame)  # pyright: ignore[reportPrivateUsage]
        self.assertIsNone(observer._check.shot)  # pyright: ignore[reportPrivateUsage]


class StaysOnHardware(RuntimeCase):
    """I1: a running assignment never stays on simulator data outside a development build."""

    dev = False

    async def test_a_restart_in_demo_mode_switches_to_hardware_on_the_first_tick(self) -> None:
        ps = await self.running()
        again = self.restart(ps, mode="demo")
        self.assertEqual(self.engine.mode, "demo")
        self.assertEqual(again.manager.active().state, AssignmentState.ACTIVE)  # type: ignore[union-attr]
        self.wall += 1
        await again.tick(utc(self.wall))
        self.switch.assert_awaited_once_with("hardware")
        self.assertEqual(self.engine.mode, "hardware")
        self.wall += 1
        await again.tick(utc(self.wall))
        self.switch.assert_awaited_once()

    async def test_a_failed_switch_is_retried_every_five_seconds_and_logged(self) -> None:
        ps = await self.running()
        again = self.restart(ps, mode="demo")
        self.switch.side_effect = RuntimeError("camera busy")
        with self.assertLogs("backend.parentsense.runtime", logging.ERROR):
            await again.tick(utc(self.wall + 1))
        self.assertEqual(self.switch.await_count, 1)
        await again.tick(utc(self.wall + 1.25))
        await again.tick(utc(self.wall + 5.5))  # 4.5 s after the attempt: too soon
        self.assertEqual(self.switch.await_count, 1)
        with self.assertLogs("backend.parentsense.runtime", logging.ERROR):
            await again.tick(utc(self.wall + 6.0))  # 5 s after it
        self.assertEqual(self.switch.await_count, 2)
        self.switch.side_effect = self.real_switch
        await again.tick(utc(self.wall + 11.0))
        self.assertEqual(self.switch.await_count, 3)
        self.assertEqual(self.engine.mode, "hardware")
        await again.tick(utc(self.wall + 20.0))
        self.assertEqual(self.switch.await_count, 3)

    async def test_a_failed_switch_still_feeds_the_ledger(self) -> None:
        ps = await self.running()
        again = self.restart(ps, mode="demo")
        self.switch.side_effect = RuntimeError("camera busy")
        with self.assertLogs("backend.parentsense.runtime", logging.ERROR):
            await again.tick(utc(self.wall + 2))
        ledger = again.manager.ledger("a1")
        assert ledger is not None
        self.assertGreater(ledger.horizon, utc(self.wall))  # type: ignore[operator]

    async def test_nothing_running_or_hardware_already_means_no_switch(self) -> None:
        idle = self.runtime("demo")
        await idle.tick(utc(self.wall + 1))
        self.switch.assert_not_awaited()
        ps = await self.running("hardware")
        await ps.tick(utc(self.wall + 10))
        self.switch.assert_not_awaited()


class DevKeepsDemo(RuntimeCase):
    async def test_a_development_build_never_switches(self) -> None:
        ps = await self.running()
        again = self.restart(ps, mode="demo")
        await again.tick(utc(self.wall + 1))
        self.switch.assert_not_awaited()
        self.assertEqual(self.engine.mode, "demo")


class PreviewOff(RuntimeCase):
    """I2: a window never shows the camera preview."""

    async def test_start_turns_the_preview_off(self) -> None:
        ps = self.runtime()
        ps.store.upsert(make())
        await ps.start("a1")
        self.preview_off.assert_awaited_once()

    async def test_a_failed_start_leaves_the_preview_alone(self) -> None:
        ps = self.runtime()
        with self.assertRaises(Exception):
            await ps.start("nope")
        self.preview_off.assert_not_awaited()

    async def test_auto_start_turns_the_preview_off(self) -> None:
        ps = self.runtime()
        ps.store.upsert(make())
        self.wall += 1
        with patch("backend.parentsense.runtime.ledger_input_from_state", return_value=make_input(present=True)):
            await ps.tick(utc(self.wall))
        self.assertIsNotNone(ps.manager.active())
        self.preview_off.assert_awaited_once()

    async def test_a_recovered_running_assignment_turns_it_off_on_the_first_tick(self) -> None:
        ps = await self.running()
        again = self.restart(ps)
        self.preview_off.assert_not_awaited()  # construction cannot await
        self.wall += 1
        await again.tick(utc(self.wall))
        self.preview_off.assert_awaited_once()
        self.wall += 1
        await again.tick(utc(self.wall))
        self.preview_off.assert_awaited_once()

    async def test_a_failure_is_retried_on_the_next_tick(self) -> None:
        ps = await self.running()
        again = self.restart(ps)
        self.preview_off.side_effect = [RuntimeError("busy"), None]
        self.wall += 1
        with self.assertLogs("backend.parentsense.runtime", logging.ERROR):
            await again.tick(utc(self.wall))
        self.wall += 1
        await again.tick(utc(self.wall))
        self.assertEqual(self.preview_off.await_count, 2)
        self.wall += 1
        await again.tick(utc(self.wall))
        self.assertEqual(self.preview_off.await_count, 2)

    async def test_nothing_running_leaves_the_preview_alone(self) -> None:
        ps = self.runtime()
        await ps.tick(utc(self.wall + 1))
        self.preview_off.assert_not_awaited()


class ClockBehindTheCheckpoint(RuntimeCase):
    """I3: ledger time never runs backwards across a restart."""

    async def test_new_seconds_are_labelled_after_the_recovered_ledger(self) -> None:
        ps = await self.running()
        ledger = ps.manager.ledger("a1")
        assert ledger is not None
        newest = ledger.horizon
        assert newest is not None
        ps.close()
        self.wall -= 3600  # the Pi comes back an hour behind (no battery-backed clock)
        with self.assertLogs("backend.parentsense.lifecycle", logging.WARNING):
            again = self.runtime()
        for _ in range(3):
            self.wall += 1
            await again.tick(utc(self.wall))
        ledger = again.manager.ledger("a1")
        assert ledger is not None
        starts = [run.start for run in ledger.runs()]
        self.assertEqual(starts, sorted(starts))
        self.assertEqual(ledger.horizon, newest + timedelta(seconds=3))
        self.assertTrue(all(run.category is not LedgerCategory.offline for run in ledger.runs()))
        self.assertTrue(again.manager.clock_unsynced("a1"))
        self.assertTrue(ledger.clock_unsynced)


class CleanShutdown(RuntimeCase):
    """M1: close() checkpoints, so a clean stop drops no seconds."""

    async def test_close_checkpoints_the_running_ledger(self) -> None:
        ps = await self.running()
        ps.close()
        peek = AssignmentStore(self.path)
        self.addCleanup(peek.close)
        loaded = peek.load_ledger("a1", 1)
        assert loaded is not None
        snapshot, checkpoint_at = loaded
        self.assertEqual(sum(run.seconds for run in snapshot.runs), 3)  # fewer than the 10 s cadence
        self.assertEqual(checkpoint_at, utc(self.wall))

    async def test_a_failing_checkpoint_still_closes_the_store(self) -> None:
        ps = self.runtime()
        with patch.object(ps.manager, "checkpoint_running", side_effect=RuntimeError("disk")):
            with self.assertLogs("backend.parentsense.runtime", logging.ERROR):
                ps.close()
        with self.assertRaises(Exception):
            ps.store.get("a1")  # closed


class DemoFixture(RuntimeCase):
    """I5: the demo items land on today and a reload never resets them."""

    fixture = str(FIXTURE)

    def setUp(self) -> None:
        super().setUp()
        self.wall = datetime(2027, 3, 5, 3, 0, tzinfo=UTC).timestamp()  # 10:00 on 2027-03-05 in Bangkok

    async def test_items_are_shifted_to_today_in_bangkok(self) -> None:
        ps = self.runtime()
        items = ps.store.all()
        self.assertEqual(len(items), 2)
        for item in items:
            self.assertEqual(item.start_after.astimezone(UTC).strftime("%Y-%m-%d"), "2027-03-05")
        self.assertEqual(items[0].start_after, datetime(2027, 3, 5, 9, 0, tzinfo=UTC))
        self.assertEqual(items[1].due_by, datetime(2027, 3, 5, 12, 30, tzinfo=UTC))

    async def test_a_restart_does_not_reset_progress_or_times(self) -> None:
        ps = self.runtime()
        ps.manager.mark_seen("a-demo-math", utc(self.wall))
        ps.manager.start("a-demo-read", utc(self.wall))
        ps.manager.finish("a-demo-read", utc(self.wall + 5))
        before = {a.assignment_id: a for a in ps.store.all()}
        self.wall += 86400  # tomorrow: the stored items stay as they are
        again = self.restart(ps)
        self.assertEqual({a.assignment_id: a for a in again.store.all()}, before)
        self.assertEqual(before["a-demo-read"].state, AssignmentState.FINISHED)


if __name__ == "__main__":
    unittest.main()
