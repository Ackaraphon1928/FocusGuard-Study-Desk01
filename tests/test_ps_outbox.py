import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from parentsense_contracts.mqtt import Envelope

from backend.parentsense.cloud.outbox import Outbox

NOW = datetime(2026, 12, 1, tzinfo=UTC)


def envelope(at: datetime = NOW) -> Envelope:
    return Envelope(event_id=str(uuid4()), thing_id="desk001", ts=at, source="hardware", clock_synced=True)


class OutboxTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "outbox.sqlite"
        self.outbox = Outbox(self.path, max_rows=3)
        self.addCleanup(self.outbox.close)

    def test_order_and_ack(self) -> None:
        for name in ("one", "two", "three"):
            self.outbox.enqueue(name, envelope(), qos=1)
        rows = self.outbox.peek(2)
        self.assertEqual([row.topic for row in rows], ["one", "two"])
        self.outbox.ack([row.id for row in rows])
        self.assertEqual([row.topic for row in self.outbox.peek(10)], ["three"])

    def test_survives_restart(self) -> None:
        self.outbox.enqueue("one", envelope(), qos=1)
        reopened = Outbox(self.path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.peek(1), self.outbox.peek(1))

    def test_replay_keeps_message_ts(self) -> None:
        self.outbox.enqueue("old", envelope(), qos=1)
        self.outbox.enqueue("new", envelope(NOW + timedelta(hours=1)), qos=1)
        first, second = self.outbox.peek(2)
        self.assertEqual(Envelope.model_validate_json(first.payload_json).ts, NOW)
        self.assertEqual(Envelope.model_validate_json(second.payload_json).ts, NOW + timedelta(hours=1))

    def test_full_outbox_drops_qos_zero_first_and_counts_qos_one_loss(self) -> None:
        self.outbox.enqueue("one", envelope(), qos=1)
        self.outbox.enqueue("best effort", envelope(), qos=0)
        self.outbox.enqueue("two", envelope(), qos=1)
        self.outbox.enqueue("three", envelope(), qos=1)
        self.outbox.enqueue("new best effort", envelope(), qos=0)
        self.assertEqual([r.topic for r in self.outbox.peek(5)], ["one", "two", "three"])
        self.outbox.enqueue("four", envelope(), qos=1)
        self.assertEqual(self.outbox.depth(), 3)
        self.assertEqual([r.topic for r in self.outbox.peek(5)], ["two", "three", "four"])
        self.assertEqual(self.outbox.dropped(), 3)
        reopened = Outbox(self.path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.dropped(), 3)
