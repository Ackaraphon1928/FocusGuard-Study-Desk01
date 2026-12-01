import hashlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "infra" / "scripts" / "classify_plan.py"


def load_script():
    spec = importlib.util.spec_from_file_location("classify_plan", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mod = load_script()

LAMBDA = "aws_lambda_function"


def env(**variables: str) -> list[dict[str, Any]]:
    return [{"variables": variables}]


def lam(before: dict[str, Any], after: dict[str, Any], unknown: dict[str, Any] | None = None):
    return rc("aws_lambda_function.api", LAMBDA, ["update"], before, after, unknown)


def rc(
    address: str,
    type_: str,
    actions: Any,
    before: Any = None,
    after: Any = None,
    unknown: Any = None,
) -> dict[str, Any]:
    return {
        "address": address,
        "type": type_,
        "change": {
            "actions": actions,
            "before": before,
            "after": after,
            "after_unknown": unknown if unknown is not None else {},
        },
    }


def plan(*changes: dict[str, Any]) -> dict[str, Any]:
    return {"format_version": "1.2", "resource_changes": list(changes)}


BASE = {
    "function_name": "api",
    "memory_size": 256,
    "source_code_hash": "old",
    "filename": "out/lambda.zip",
    "environment": env(A="1"),
}


def with_(**kw: Any) -> dict[str, Any]:
    return {**BASE, **kw}


class ClassifyTest(unittest.TestCase):
    def test_noop_and_read_is_none(self):
        p = plan(
            rc("aws_s3_bucket.a", "aws_s3_bucket", ["no-op"], {}, {}),
            rc("data.aws_caller_identity.c", "aws_caller_identity", ["read"]),
        )
        self.assertEqual(mod.classify(p), "none")
        self.assertEqual(mod.changes(p), [])

    def test_plan_without_changes_key_is_none_only_with_format_version(self):
        self.assertEqual(mod.classify({"format_version": "1.2"}), "none")
        self.assertEqual(mod.classify({"format_version": "1.2", "resource_changes": []}), "none")

    def test_lambda_code_update_is_auto(self):
        before = with_(last_modified="a", version="1", qualified_arn="x:1", qualified_invoke_arn="y:1")
        after = with_(
            source_code_hash="new",
            filename="out/lambda2.zip",
            last_modified="b",
            version="2",
            qualified_arn="x:2",
            qualified_invoke_arn="y:2",
        )
        self.assertEqual(mod.classify(plan(lam(before, after))), "auto")

    def test_lambda_computed_unknowns_are_auto(self):
        after = with_(source_code_hash="new")
        unknown = {"last_modified": True, "version": True, "qualified_arn": True}
        self.assertEqual(mod.classify(plan(lam(BASE, after, unknown))), "auto")

    def test_lambda_unknown_other_attr_is_approve(self):
        after = with_(source_code_hash="new")
        self.assertEqual(mod.classify(plan(lam(BASE, after, {"role": True}))), "approve")

    def test_lambda_env_add_or_change_is_auto(self):
        added = with_(environment=env(A="1", B="2"))
        changed = with_(environment=env(A="9"))
        self.assertEqual(mod.classify(plan(lam(BASE, added))), "auto")
        self.assertEqual(mod.classify(plan(lam(BASE, changed))), "auto")

    def test_lambda_env_from_none_or_empty_is_auto(self):
        for before_env in ([], None, [{"variables": None}], [{}]):
            before = with_(environment=before_env)
            after = with_(environment=env(A="1"))
            self.assertEqual(mod.classify(plan(lam(before, after))), "auto", before_env)

    def test_lambda_env_key_removed_is_approve(self):
        before = with_(environment=env(GEMINI_PROJECT_ID="p", A="1"))
        after = with_(environment=env(A="1"))
        self.assertEqual(mod.classify(plan(lam(before, after))), "approve")

    def test_lambda_env_emptied_is_approve(self):
        for after_env in ([], None, [{"variables": None}], [{"variables": {}}]):
            after = with_(environment=after_env)
            self.assertEqual(mod.classify(plan(lam(BASE, after))), "approve", after_env)

    def test_lambda_env_unknown_values_keep_their_keys(self):
        before = with_(environment=env(A="1"))
        after = with_(environment=[{"variables": {}}])
        unknown = {"environment": [{"variables": {"A": True}}]}
        self.assertEqual(mod.classify(plan(lam(before, after, unknown))), "auto")

    def test_lambda_env_wholly_unknown_is_approve(self):
        before = with_(environment=env(A="1"))
        for unknown in ({"environment": True}, {"environment": [{"variables": True}]}):
            self.assertEqual(mod.classify(plan(lam(before, before, unknown))), "approve", unknown)

    def test_lambda_env_extra_structure_is_approve(self):
        after = with_(environment=[{"variables": {"A": "1"}}, {"variables": {}}])
        self.assertEqual(mod.classify(plan(lam(BASE, after))), "approve")
        after = with_(environment={"variables": {"A": "2"}})
        self.assertEqual(mod.classify(plan(lam(BASE, after))), "approve")
        after = with_(environment=[{"variables": {"A": "2"}, "other": 1}])
        self.assertEqual(mod.classify(plan(lam(BASE, after))), "approve")

    def test_lambda_other_attr_is_approve(self):
        after = with_(memory_size=512, source_code_hash="new")
        self.assertEqual(mod.classify(plan(lam(BASE, after))), "approve")

    def test_lambda_attribute_added_or_removed_is_approve(self):
        after = {**BASE, "timeout": 30}
        self.assertEqual(mod.classify(plan(lam(BASE, after))), "approve")
        after = {k: v for k, v in BASE.items() if k != "memory_size"}
        self.assertEqual(mod.classify(plan(lam(BASE, after))), "approve")

    def test_lambda_update_with_no_visible_difference_is_approve(self):
        self.assertEqual(mod.classify(plan(lam(BASE, dict(BASE)))), "approve")

    def test_lambda_update_without_before_after_is_approve(self):
        self.assertEqual(mod.classify(plan(lam(None, BASE))), "approve")  # type: ignore[arg-type]
        self.assertEqual(mod.classify(plan(lam(BASE, None))), "approve")  # type: ignore[arg-type]

    def test_create_delete_replace_forget_are_approve(self):
        for actions in (
            ["create"],
            ["delete"],
            ["delete", "create"],
            ["create", "delete"],
            ["forget"],
        ):
            for type_ in (LAMBDA, "aws_s3_bucket"):
                p = plan(rc("x.y", type_, actions, BASE, BASE))
                self.assertEqual(mod.classify(p), "approve", (actions, type_))

    def test_non_lambda_update_is_approve(self):
        p = plan(rc("aws_iam_role.r", "aws_iam_role", ["update"], {"a": 1}, {"a": 2}))
        self.assertEqual(mod.classify(p), "approve")

    def test_one_bad_change_among_good_is_approve(self):
        good = lam(BASE, with_(source_code_hash="new"))
        bad = rc("aws_s3_bucket.b", "aws_s3_bucket", ["create"])
        self.assertEqual(mod.classify(plan(good, bad)), "approve")
        self.assertEqual(mod.classify(plan(good)), "auto")

    def test_noop_with_import_or_move_is_not_none(self):
        imp = rc("aws_s3_bucket.a", "aws_s3_bucket", ["no-op"], {}, {})
        imp["change"]["importing"] = {"id": "x"}
        self.assertEqual(mod.classify(plan(imp)), "approve")
        self.assertEqual(mod.changes(plan(imp)), [("aws_s3_bucket.a", "no-op+import")])
        moved = rc("aws_s3_bucket.a", "aws_s3_bucket", ["no-op"], {}, {})
        moved["previous_address"] = "aws_s3_bucket.old"
        self.assertEqual(mod.classify(plan(moved)), "approve")

    def test_errored_plan_is_approve(self):
        p = plan(lam(BASE, with_(source_code_hash="new")))
        p["errored"] = True
        self.assertEqual(mod.classify(p), "approve")

    def test_garbage_is_approve(self):
        garbage: list[Any] = [
            {},
            [],
            None,
            "x",
            3,
            {"resource_changes": "nope"},
            {"resource_changes": [None]},
            {"resource_changes": [{}]},
            {"resource_changes": [{"address": "a", "type": LAMBDA, "change": {}}]},
            {"resource_changes": [{"address": "a", "type": LAMBDA, "change": {"actions": "update"}}]},
            {"resource_changes": [{"address": "a", "type": LAMBDA, "change": {"actions": 5}}]},
            {"resource_changes": [{"address": "a", "type": LAMBDA, "change": {"actions": [1]}}]},
            {"resource_changes": [{"address": "a", "type": LAMBDA, "change": {"actions": []}}]},
            {"resource_changes": [{"address": "a", "type": LAMBDA, "change": None}]},
            {"format_version": "1.2", "resource_changes": {}},
            {"format_version": 1},
        ]
        for g in garbage:
            self.assertEqual(mod.classify(g), "approve", g)
            mod.changes(g)
            mod.fingerprint(g)

    def test_unsupported_top_level_signals_are_approve(self):
        good = plan(lam(BASE, with_(source_code_hash="new")))
        self.assertEqual(mod.classify(good), "auto")
        signals: dict[str, Any] = {
            "action_invocations": [{"address": "action.aws_lambda_invoke.x"}],
            "deferred_changes": [{"reason": "x"}],
            "complete": False,
            "something_new": {"a": 1},
            "other_new": True,
        }
        for key, value in signals.items():
            p = {**good, key: value}
            self.assertEqual(mod.classify(p), "approve", key)
            self.assertEqual(mod.changes(p), [(mod.PLAN_UNSUPPORTED, "unknown")], key)
        # a plan with nothing to do is still none, but not when it carries a signal
        self.assertEqual(mod.classify({"format_version": "1.2", "deferred_changes": [1]}), "approve")
        self.assertEqual(mod.classify({"format_version": "1.2", "action_invocations": [1]}), "approve")

    def test_output_only_changes_are_auto(self):
        for action in ("create", "update", "delete"):
            p = {**plan(), "output_changes": {"portal_api_url": {"actions": [action]}}}
            self.assertEqual(mod.classify(p), "auto", action)
        # a plan with no resource_changes key at all
        p = {"format_version": "1.2", "output_changes": {"o": {"actions": ["create"]}}}
        self.assertEqual(mod.classify(p), "auto")

    def test_noop_outputs_stay_none(self):
        p = {**plan(), "output_changes": {"o": {"actions": ["no-op"]}}}
        self.assertEqual(mod.classify(p), "none")
        self.assertEqual(mod.classify({**plan(), "output_changes": {}}), "none")
        self.assertEqual(mod.classify({**plan(), "output_changes": None}), "none")

    def test_output_plus_other_resource_change_is_approve(self):
        outputs = {"o": {"actions": ["create"]}}
        p = plan(rc("aws_s3_bucket.a", "aws_s3_bucket", ["update"], {"a": 1}, {"a": 2}))
        self.assertEqual(mod.classify({**p, "output_changes": outputs}), "approve")

    def test_output_plus_lambda_update_is_auto(self):
        good = plan(lam(BASE, with_(source_code_hash="new")))
        p = {**good, "output_changes": {"o": {"actions": ["update"]}}}
        self.assertEqual(mod.classify(p), "auto")

    def test_odd_output_changes_are_approve(self):
        for bad in (
            [],
            "x",
            {"o": "x"},
            {"o": {}},
            {"o": {"actions": []}},
            {"o": {"actions": ["create", 1]}},
            {"o": {"actions": ["explode"]}},
            {"o": {"actions": "create"}},
        ):
            self.assertEqual(mod.classify({**plan(), "output_changes": bad}), "approve", bad)
        good = plan(lam(BASE, with_(source_code_hash="new")))
        self.assertEqual(
            mod.classify({**good, "output_changes": {"o": {"actions": ["explode"]}}}), "approve"
        )

    def test_output_changes_are_listed_and_fingerprinted(self):
        p = {**plan(), "output_changes": {"b": {"actions": ["create"]}, "a": {"actions": ["no-op"]}}}
        self.assertEqual(mod.changes(p), [("output.b", "create")])
        self.assertNotEqual(mod.fingerprint(p), mod.fingerprint(plan()))

    def test_output_only_not_applyable_is_approve(self):
        p = {**plan(), "output_changes": {"o": {"actions": ["create"]}}, "applyable": False}
        self.assertEqual(mod.classify(p), "approve")

    def test_applyable_false_with_changes_is_approve(self):
        good = plan(lam(BASE, with_(source_code_hash="new")))
        p = {**good, "applyable": False}
        self.assertEqual(mod.classify(p), "approve")
        self.assertEqual(mod.changes(p), mod.changes(good))

    def test_empty_plan_not_applyable_is_none(self):
        p = {
            **plan(rc("aws_s3_bucket.a", "aws_s3_bucket", ["no-op"], {}, {})),
            "applyable": False,
            "complete": True,
        }
        self.assertEqual(mod.classify(p), "none")
        self.assertEqual(mod.classify({"format_version": "1.2", "applyable": False}), "none")

    def test_known_or_empty_top_level_keys_stay_auto(self):
        good = plan(lam(BASE, with_(source_code_hash="new")))
        extras: dict[str, Any] = {
            "terraform_version": "1.15.9",
            "planned_values": {"root_module": {}},
            "output_changes": {"o": {"actions": ["update"]}},
            "prior_state": {"values": {}},
            "configuration": {"provider_config": {}},
            "relevant_attributes": [{"resource": "x"}],
            "variables": {"v": {"value": "x"}},
            "checks": [{"status": "pass"}],
            "timestamp": "2026-12-01T00:00:00Z",
            "applyable": True,
            "complete": True,
            "errored": False,
            "action_invocations": [],
            "deferred_changes": [],
            "unknown_but_empty": {},
        }
        self.assertEqual(mod.classify({**good, **extras}), "auto")

    def test_resource_drift_alone_does_not_block_auto(self):
        good = plan(lam(BASE, with_(source_code_hash="new")))
        drift = {**good, "resource_drift": [{"address": "aws_s3_bucket.a", "change": {"actions": ["update"]}}]}
        self.assertEqual(mod.classify(drift), "auto")
        self.assertEqual(mod.changes(drift), mod.changes(good))

    def test_garbage_shows_up_in_changes(self):
        self.assertTrue(mod.changes({}))
        self.assertTrue(mod.changes({"resource_changes": [{}]}))


class ChangesTest(unittest.TestCase):
    def test_changes_sorted_and_joined(self):
        p = plan(
            rc("b.b", "t", ["update"]),
            rc("a.a", "t", ["delete", "create"]),
            rc("c.c", "t", ["no-op"]),
            rc("d.d", "t", ["read"]),
        )
        self.assertEqual(mod.changes(p), [("a.a", "delete+create"), ("b.b", "update")])

    def test_fingerprint_order_independent_and_change_sensitive(self):
        a = rc("a.a", "t", ["update"])
        b = rc("b.b", "t", ["create"])
        c = rc("c.c", "t", ["delete"])
        self.assertEqual(mod.fingerprint(plan(a, b)), mod.fingerprint(plan(b, a)))
        self.assertNotEqual(mod.fingerprint(plan(a, b)), mod.fingerprint(plan(a, b, c)))
        expected = hashlib.sha256(b"a.a update\nb.b create").hexdigest()
        self.assertEqual(mod.fingerprint(plan(a, b)), expected)

    def test_fingerprint_changes_with_action(self):
        self.assertNotEqual(
            mod.fingerprint(plan(rc("a.a", "t", ["update"]))),
            mod.fingerprint(plan(rc("a.a", "t", ["delete"]))),
        )


class RedactTest(unittest.TestCase):
    def test_redact_account_email_pem(self):
        self.assertEqual(
            mod.redact("arn:aws:iam::123456789012:role/x", None),
            "arn:aws:iam::***:role/x",
        )
        self.assertEqual(mod.redact("mail a.b@example.com now", None), "mail ***@*** now")
        pem = "-----BEGIN RSA PRIVATE KEY-----\nabc\ndef\n-----END RSA PRIVATE KEY-----"
        self.assertEqual(mod.redact(f"k:\n{pem}\nend", None), "k:\n[redacted PEM]\nend")
        self.assertEqual(mod.redact("acct 123456789012 here", "123456789012"), "acct *** here")
        self.assertEqual(mod.redact("acct 123456789012 here", None), "acct 123456789012 here")

    def test_redact_arn_variants(self):
        self.assertEqual(
            mod.redact("arn:aws:lambda:ap-southeast-1:123456789012:function:f", None),
            "arn:aws:lambda:ap-southeast-1:***:function:f",
        )
        self.assertEqual(
            mod.redact("arn:aws-cn:s3:::bucket arn:aws:sts::123456789012:assumed-role/r/s", None),
            "arn:aws-cn:s3:::bucket arn:aws:sts::***:assumed-role/r/s",
        )

    def test_redact_truncated_pem_to_end(self):
        text = "before\n-----BEGIN CERTIFICATE-----\nAAAA\nBBBB"
        self.assertEqual(mod.redact(text, None), "before\n[redacted PEM]")

    def test_redact_pem_with_error_prefixes(self):
        text = "│ -----BEGIN PRIVATE KEY-----\n│ AAA\n│ -----END PRIVATE KEY-----\n│ next"
        self.assertEqual(mod.redact(text, None), "│ [redacted PEM]\n│ next")

    def test_redact_multiple_and_account_id_edge(self):
        self.assertEqual(mod.redact("a@b.io, c@d.org", None), "***@***, ***@***")
        self.assertEqual(mod.redact("abc", ""), "abc")
        self.assertEqual(
            mod.redact("x1234567890123y", "123456789012"), "x***3y"
        )


class CliTest(unittest.TestCase):
    def run_cli(self, argv: list[str], stdin: str, env_: dict[str, str] | None = None) -> str:
        out = io.StringIO()
        with (
            mock.patch("sys.stdin", io.StringIO(stdin)),
            mock.patch.dict(os.environ, env_ or {}, clear=False),
            redirect_stdout(out),
        ):
            mod.main(argv)
        return out.getvalue()

    def test_classify_cli_outputs_and_summary(self):
        p = plan(lam(BASE, with_(source_code_hash="new", environment=env(A="secretvalue"))))
        with tempfile.TemporaryDirectory() as d:
            summary = Path(d) / "summary.md"
            out = self.run_cli(["classify"], json.dumps(p), {"GITHUB_STEP_SUMMARY": str(summary)})
            text = summary.read_text()
        lines = out.splitlines()
        self.assertEqual(lines[0], "classification=auto")
        self.assertEqual(lines[1], f"fingerprint={mod.fingerprint(p)}")
        self.assertIn("aws_lambda_function.api", text)
        self.assertIn("update", text)
        self.assertNotIn("secretvalue", text)
        self.assertNotIn("new", text.replace("update", ""))

    def test_classify_cli_without_summary_env(self):
        env_ = {k: v for k, v in os.environ.items() if k != "GITHUB_STEP_SUMMARY"}
        with mock.patch.dict(os.environ, env_, clear=True):
            out = self.run_cli(["classify"], json.dumps({"format_version": "1.2"}))
        self.assertIn("classification=none", out)

    def test_classify_cli_invalid_json_is_approve(self):
        out = self.run_cli(["classify"], "{not json")
        self.assertIn("classification=approve", out.splitlines())
        out2 = self.run_cli(["classify"], "")
        self.assertIn("classification=approve", out2.splitlines())
        fp = [line for line in out.splitlines() if line.startswith("fingerprint=")]
        fp2 = [line for line in out2.splitlines() if line.startswith("fingerprint=")]
        self.assertEqual(len(fp), 1)
        self.assertNotEqual(fp, fp2)

    def test_unexpected_error_in_classify_is_approve_without_traceback(self):
        err = io.StringIO()
        with mock.patch.object(mod, "classify", side_effect=RuntimeError("secretvalue")):
            with redirect_stderr(err):
                out = self.run_cli(["classify"], json.dumps(plan()))
        lines = out.splitlines()
        self.assertEqual(lines[0], "classification=approve")
        self.assertTrue(lines[1].startswith("fingerprint=error-"))
        self.assertNotIn("secretvalue", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())
        with mock.patch.object(mod, "classify", side_effect=RuntimeError("x")):
            with redirect_stderr(io.StringIO()):
                out2 = self.run_cli(["classify"], json.dumps(plan()))
        self.assertNotEqual(lines[1], out2.splitlines()[1])

    def test_unexpected_error_in_redact_exits_nonzero_without_traceback(self):
        err = io.StringIO()
        with mock.patch.object(mod, "redact", side_effect=RuntimeError("secretvalue")):
            with redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
                self.run_cli(["redact"], "text")
        self.assertNotEqual(ctx.exception.code, 0)
        self.assertNotIn("secretvalue", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())
        self.assertTrue(err.getvalue().strip())

    def test_summary_escapes_table_cells(self):
        p = plan(rc('aws_x.a["b|c"]', "aws_x", ["create"]))
        with tempfile.TemporaryDirectory() as d:
            summary = Path(d) / "s.md"
            self.run_cli(["classify"], json.dumps(p), {"GITHUB_STEP_SUMMARY": str(summary)})
            text = summary.read_text()
        for line in text.splitlines():
            if "aws_x" in line:
                self.assertEqual(line.count("|") - line.count("\\|"), 3, line)

    def test_summary_redacts_account_id_and_carriage_returns(self):
        p = plan(rc("aws_x.a_123456789012\rb\nc", "aws_x", ["create"]))
        with tempfile.TemporaryDirectory() as d:
            summary = Path(d) / "s.md"
            self.run_cli(
                ["classify"],
                json.dumps(p),
                {"GITHUB_STEP_SUMMARY": str(summary), "AWS_ACCOUNT_ID": "123456789012"},
            )
            text = summary.read_text()
        self.assertNotIn("123456789012", text)
        self.assertNotIn("\r", text)
        self.assertEqual(len([ln for ln in text.splitlines() if "aws_x" in ln]), 1)

    def test_redact_cli(self):
        out = self.run_cli(
            ["redact", "--account-id", "123456789012"],
            "boom arn:aws:iam::123456789012:role/x 123456789012 a@b.co\n",
        )
        self.assertEqual(out, "boom arn:aws:iam::***:role/x *** ***@***\n")


if __name__ == "__main__":
    unittest.main()
