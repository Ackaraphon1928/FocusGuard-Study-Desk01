import unittest

from backend.models import EventRecord
from backend.sinks import BuzzerSink


class FakeBuzzer:
    def __init__(self) -> None:
        self.calls: list[tuple[int, float, float]] = []

    def beep(self, count: int = 1, on_s: float = 0.15, off_s: float = 0.10) -> bool:
        self.calls.append((count, on_s, off_s))
        return True


def event(pattern: str | None = None, *, mode: str = "hardware", beep: bool = True) -> EventRecord:
    record: dict[str, object] = {
        "id": "e", "event_type": "POSTURE_WARNING", "severity": "warning", "message": "m",
        "timestamp": "2026-12-01T10:00:00Z", "mode": mode, "vision_source": "hardware_camera", "vision_input": None,
        "beep": beep,
    }
    if pattern is not None:
        record["beep_pattern"] = pattern
    return record  # type: ignore[return-value]


class BeepPatternTests(unittest.TestCase):
    def sink(self, *, enabled: bool = True, gentle: bool = False) -> tuple[BuzzerSink, FakeBuzzer]:
        buzzer = FakeBuzzer()
        return BuzzerSink(buzzer, enabled=lambda: enabled, gentle=lambda: gentle), buzzer  # type: ignore[arg-type]

    def test_the_default_is_the_warning_pair(self) -> None:
        sink, buzzer = self.sink()
        sink.handle(event())
        self.assertEqual(buzzer.calls, [(2, 0.12, 0.08)])

    def test_each_pattern(self) -> None:
        for pattern, expected in {
            "warning": (2, 0.12, 0.08), "gentle": (1, 0.3, 0.0), "nudge": (1, 0.08, 0.0), "enforcement": (3, 0.15, 0.10),
        }.items():
            with self.subTest(pattern=pattern):
                sink, buzzer = self.sink()
                sink.handle(event(pattern))
                self.assertEqual(buzzer.calls, [expected])

    def test_enforcement_ignores_buzzer_enabled(self) -> None:
        sink, buzzer = self.sink(enabled=False)
        sink.handle(event("enforcement"))
        self.assertEqual(buzzer.calls, [(3, 0.15, 0.10)])

    def test_guardian_nudge_ignores_buzzer_enabled(self) -> None:
        sink, buzzer = self.sink(enabled=False)
        sink.handle(event("nudge"))
        self.assertEqual(buzzer.calls, [(1, 0.08, 0.0)])

    def test_the_other_patterns_respect_buzzer_enabled(self) -> None:
        for pattern in (None, "warning", "gentle"):
            with self.subTest(pattern=pattern):
                sink, buzzer = self.sink(enabled=False)
                sink.handle(event(pattern))
                self.assertEqual(buzzer.calls, [])

    def test_an_elementary_desk_gets_one_gentle_beep_for_a_warning(self) -> None:
        sink, buzzer = self.sink(gentle=True)
        sink.handle(event("warning"))
        sink.handle(event())
        self.assertEqual(buzzer.calls, [(1, 0.3, 0.0)] * 2)

    def test_enforcement_is_not_softened_for_elementary(self) -> None:
        sink, buzzer = self.sink(gentle=True)
        sink.handle(event("enforcement"))
        self.assertEqual(buzzer.calls, [(3, 0.15, 0.10)])

    def test_no_beep_flag_demo_mode_and_other_events_stay_silent(self) -> None:
        sink, buzzer = self.sink()
        sink.handle(event("enforcement", beep=False))
        sink.handle(event("enforcement", mode="demo"))
        self.assertEqual(buzzer.calls, [])


if __name__ == "__main__":
    unittest.main()
