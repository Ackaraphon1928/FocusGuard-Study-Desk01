"""The desk fetches each assignment's description off the tick thread, caches it and refetches on edits."""

import json
import unittest
from datetime import timedelta

import httpx

from parentsense_contracts.shadow import AssignmentsDesired, SettingsDesired

from backend.parentsense.cloud.briefs import BriefSync, brief_key
from backend.parentsense.cloud.device_client import AuthenticatedClient
from backend.parentsense.cloud.shadows import ShadowSync
from backend.parentsense.family import FamilyRulesStore
from tests.test_ps_lifecycle import S, T0, LifecycleCase, make
from tests.test_ps_shadow_sync import FakeShadowBridge, item


class BriefCase(LifecycleCase):
    def setUp(self) -> None:
        super().setUp()
        self.clock_now = 1_000.0
        self.requests: list[httpx.Request] = []
        self.descriptions: dict[str, str | None] = {"a1": "Exercises 1-12 on page 47."}
        self.failure: int | Exception | None = None
        self.client = AuthenticatedClient("https://device.example", token="", raise_on_unexpected_status=True)
        self.use(self.respond)
        self.briefs = BriefSync(self.store, self.client, "desk001", monotonic=lambda: self.clock_now)

    def use(self, handler) -> None:
        http = httpx.Client(base_url="https://device.example", transport=httpx.MockTransport(handler))
        self.addCleanup(http.close)
        self.client.set_httpx_client(http)

    def respond(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if isinstance(self.failure, Exception):
            raise self.failure
        if self.failure is not None:
            return httpx.Response(self.failure)
        assignment_id = request.url.path.split("/")[-2]
        if assignment_id not in self.descriptions:
            return httpx.Response(404)
        return httpx.Response(
            200, json={"assignment_id": assignment_id, "description": self.descriptions[assignment_id]},
        )


class BriefFetchTests(BriefCase):
    def test_fetches_and_caches_the_description_in_ps_kv(self) -> None:
        self.assertIsNone(self.briefs.description("a1"))
        self.briefs.request("a1")
        self.briefs.run_once()
        self.assertEqual(self.requests[0].url.path, "/v1/devices/desk001/assignments/a1/brief")
        self.assertEqual(self.briefs.description("a1"), "Exercises 1-12 on page 47.")
        self.assertEqual(
            json.loads(self.store.get_kv(brief_key("a1")) or ""), {"description": "Exercises 1-12 on page 47."},
        )
        self.briefs.run_once()
        self.assertEqual(len(self.requests), 1)

    def test_no_description_is_cached_as_fetched_but_empty(self) -> None:
        self.descriptions["a1"] = None
        self.briefs.request("a1")
        self.briefs.run_once()
        self.assertIsNone(self.briefs.description("a1"))
        self.assertTrue(self.briefs.fetched("a1"))

    def test_survives_a_new_instance(self) -> None:
        self.briefs.request("a1")
        self.briefs.run_once()
        again = BriefSync(self.store, self.client, "desk001")
        self.assertEqual(again.description("a1"), "Exercises 1-12 on page 47.")

    def test_offline_retries_with_backoff_then_catches_up(self) -> None:
        self.failure = httpx.ConnectError("offline")
        self.briefs.request("a1")
        delay = self.briefs.run_once()
        self.assertEqual((len(self.requests), delay), (1, 5.0))
        self.briefs.run_once()
        self.assertEqual(len(self.requests), 1)
        self.clock_now += 5
        self.assertEqual(self.briefs.run_once(), 10.0)
        self.assertEqual(len(self.requests), 2)
        self.clock_now += 10
        self.assertEqual(self.briefs.run_once(), 20.0)
        self.failure = None
        self.clock_now += 20
        self.briefs.run_once()
        self.assertEqual(self.briefs.description("a1"), "Exercises 1-12 on page 47.")
        self.assertEqual(self.briefs.run_once(), 300.0)

    def test_backoff_is_capped(self) -> None:
        self.failure = 503
        self.briefs.request("a1")
        delay = 0.0
        for _ in range(12):
            delay = self.briefs.run_once()
            self.clock_now += delay
        self.assertEqual(delay, 300.0)

    def test_forbidden_and_malformed_answers_retry_and_never_raise(self) -> None:
        for failure in (403, 500, 200):
            with self.subTest(failure=failure):
                self.failure = failure
                self.briefs.request("a1")
                self.briefs.run_once()
                self.assertIsNone(self.briefs.description("a1"))
                self.clock_now += 1000

    def test_an_unknown_assignment_gives_up_after_a_few_tries(self) -> None:
        self.briefs.request("ghost")
        for _ in range(5):
            self.briefs.run_once()
            self.clock_now += 100
        self.assertEqual(len(self.requests), 3)
        self.assertIsNone(self.briefs.description("ghost"))

    def test_a_request_during_a_fetch_is_not_lost(self) -> None:
        def respond(request: httpx.Request) -> httpx.Response:
            self.briefs.request("a1")  # the guardian edits while this fetch is in flight
            return self.respond(request)

        self.use(respond)
        self.briefs.request("a1")
        self.briefs.run_once()
        self.descriptions["a1"] = "Page 48."
        self.briefs.run_once()
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.briefs.description("a1"), "Page 48.")

    def test_without_device_api_settings_nothing_is_fetched(self) -> None:
        quiet = BriefSync(self.store, None, "desk001")
        quiet.request("a1")
        quiet.start(["a1"])
        self.assertEqual(quiet.run_once(), 300.0)
        self.assertEqual(self.requests, [])
        quiet.close()

    def test_request_missing_only_asks_for_unfetched_assignments(self) -> None:
        self.store.set_kv(brief_key("a1"), json.dumps({"description": None}))
        self.briefs.request_missing(["a1", "a2"])
        self.descriptions["a2"] = "Two."
        self.briefs.run_once()
        self.assertEqual([r.url.path for r in self.requests], ["/v1/devices/desk001/assignments/a2/brief"])

    def test_a_corrupt_cache_entry_reads_as_no_description(self) -> None:
        for raw in ("not json", "[]", '{"description": 3}'):
            self.store.set_kv(brief_key("a1"), raw)
            self.assertIsNone(self.briefs.description("a1"))


class BriefShadowTests(BriefCase):
    def setUp(self) -> None:
        super().setUp()
        self.rules = FamilyRulesStore(self.store)
        self.sync = ShadowSync(FakeShadowBridge(), self.manager, self.rules, "desk001", now=lambda: T0)
        self.sync.on_brief = self.briefs.request
        self.sync.apply_settings(SettingsDesired(config_version=1, household_id="hh1", student_id="s1"), T0)

    def apply(self, version: int, *items) -> None:
        self.sync.apply_assignments(AssignmentsDesired(version=version, items=tuple(items)), T0)

    def drain(self) -> list[str]:
        before = len(self.requests)
        self.briefs.run_once()
        return [r.url.path.split("/")[-2] for r in self.requests[before:]]

    def test_a_new_assignment_is_fetched(self) -> None:
        self.apply(1, item())
        self.assertEqual(self.drain(), ["a1"])
        self.assertEqual(self.briefs.description("a1"), "Exercises 1-12 on page 47.")

    def test_a_description_only_edit_is_refetched_while_scheduled(self) -> None:
        self.apply(1, item())
        self.drain()
        self.descriptions["a1"] = "Page 48."
        self.apply(2, item())  # the Shadow item is unchanged: the description is not in it
        self.assertEqual(self.drain(), ["a1"])
        self.assertEqual(self.briefs.description("a1"), "Page 48.")

    def test_a_changed_item_is_refetched_even_when_running(self) -> None:
        self.apply(1, item())
        self.drain()
        self.manager.start("a1", T0)
        self.apply(2, item())
        self.assertEqual(self.drain(), [])
        self.apply(3, item(due_by=T0 + timedelta(hours=9)))
        self.assertEqual(self.drain(), ["a1"])

    def test_a_stale_version_asks_for_nothing(self) -> None:
        self.apply(2, item())
        self.drain()
        self.apply(2, item())
        self.assertEqual(self.drain(), [])

    def test_a_failing_requester_never_breaks_the_shadow_handler(self) -> None:
        def boom(_: str) -> None:
            raise RuntimeError("boom")

        self.sync.on_brief = boom
        with self.assertLogs("backend.parentsense.cloud.shadows", "ERROR"):
            self.apply(1, item())
        stored = self.store.get("a1")
        assert stored is not None
        self.assertEqual(stored.state, S.SCHEDULED)

    def test_other_assignments_are_left_alone(self) -> None:
        self.add(make("a2"))
        self.apply(1, item("a1"))
        self.assertEqual(self.drain(), ["a1"])


if __name__ == "__main__":
    unittest.main()
