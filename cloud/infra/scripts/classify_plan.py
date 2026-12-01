"""Decide whether a Terraform plan may deploy by itself, and redact CI logs.

Reads `terraform show -json` and answers `none`, `auto` or `approve`. Only a
Lambda code or configuration update that never removes an environment variable,
or a change to outputs alone (they touch no live resource), is `auto`. Anything
unusual, missing or unparseable is `approve`: a wrong `auto` is the one mistake
this script must not make.

It prints resource addresses and actions only, never attribute values. The
second command scrubs error text that is printed to a public Actions log.
"""

import argparse
import hashlib
import html
import json
import os
import re
import sys
from dataclasses import dataclass
from typing import Any, Literal, cast

Verdict = Literal["none", "auto", "approve"]

LAMBDA_TYPE = "aws_lambda_function"
# Attributes a Lambda code deploy or an environment edit may change. Everything
# else (memory, role, runtime, ...) needs a human.
AUTO_ATTRIBUTES = frozenset(
    {
        "source_code_hash",
        "filename",
        "last_modified",
        "version",
        "qualified_arn",
        "qualified_invoke_arn",
        "environment",
    }
)
UNKNOWN_ADDRESS = "<unknown address>"
UNPARSEABLE_PLAN = "<unparseable plan>"
PLAN_ERRORED = "<plan errored>"
PLAN_UNSUPPORTED = "<plan has unsupported content>"
# Top-level keys of `terraform show -json` on a normal plan (1.15 jsonplan, from
# memory of its source: it was not checked against a real plan). Any other key
# with a non-empty value is not understood, so the plan needs a human.
KNOWN_PLAN_KEYS = frozenset(
    {
        "format_version",
        "terraform_version",
        "planned_values",
        "resource_changes",
        "output_changes",
        "prior_state",
        "configuration",
        "relevant_attributes",
        "variables",
        "checks",
        "timestamp",
        "applyable",
        "complete",
        "errored",
        "resource_drift",
    }
)
OUTPUT_ACTIONS = frozenset({"no-op", "create", "update", "delete"})
# Must be empty or absent: side effects or unfinished work outside resource_changes.
EMPTY_PLAN_KEYS = frozenset({"action_invocations", "deferred_changes"})
_MISSING = object()


@dataclass(frozen=True)
class _Item:
    address: str
    type: str
    actions: tuple[str, ...]
    change: dict[str, Any]
    markers: tuple[str, ...]
    valid: bool

    @property
    def label(self) -> str:
        if not self.valid:
            return "unknown"
        return "+".join((*self.actions, *self.markers))

    @property
    def is_noop(self) -> bool:
        return self.valid and not self.markers and self.actions in (("no-op",), ("read",))


def _as_dict(value: object) -> dict[str, Any] | None:
    return cast(dict[str, Any], value) if isinstance(value, dict) else None


def _item(raw: object) -> _Item:
    entry = _as_dict(raw)
    if entry is None:
        return _Item(UNKNOWN_ADDRESS, "", (), {}, (), False)
    address = entry.get("address")
    type_ = entry.get("type")
    change = _as_dict(entry.get("change"))
    raw_actions = change.get("actions") if change is not None else None
    actions: tuple[str, ...] = ()
    valid = change is not None and isinstance(address, str) and isinstance(type_, str)
    if isinstance(raw_actions, list) and raw_actions:
        parts = cast(list[object], raw_actions)
        if all(isinstance(a, str) for a in parts):
            actions = tuple(cast(list[str], parts))
        else:
            valid = False
    else:
        valid = False
    markers: list[str] = []
    if change is not None and change.get("importing"):
        markers.append("import")
    if entry.get("previous_address"):
        markers.append("move")
    return _Item(
        address if isinstance(address, str) else UNKNOWN_ADDRESS,
        type_ if isinstance(type_, str) else "",
        actions,
        change if change is not None else {},
        tuple(markers),
        valid,
    )


def _unsupported(root: dict[str, Any]) -> bool:
    """True when the plan has signals that resource_changes alone doesn't cover."""
    # `applyable: false` is not checked here: Terraform sets it on a plan with no
    # changes. classify() refuses it only when there is something to apply.
    if root.get("complete") is False:
        return True
    return any(
        value and (key in EMPTY_PLAN_KEYS or key not in KNOWN_PLAN_KEYS)
        for key, value in root.items()
    )


def _items(plan: object) -> list[_Item] | None:
    """The plan's resource changes, or None when the plan can't be trusted."""
    root = _as_dict(plan)
    if root is None:
        return None
    if root.get("errored") or _unsupported(root):
        return None
    if "resource_changes" not in root:
        # A plan with no changes omits the key. A bare `{}` is not a plan.
        return [] if isinstance(root.get("format_version"), str) else None
    raw = root["resource_changes"]
    if not isinstance(raw, list):
        return None
    return [_item(entry) for entry in cast(list[object], raw)]


def _output_changes(plan: object) -> dict[str, str] | None:
    """{name: actions} for outputs that change, or None when the shape is odd."""
    root = _as_dict(plan)
    raw = root.get("output_changes") if root is not None else None
    if raw is None:
        return {}
    outputs = _as_dict(raw)
    if outputs is None:
        return None
    result: dict[str, str] = {}
    for name, entry in outputs.items():
        body = _as_dict(entry)
        actions = body.get("actions") if body is not None else None
        if not isinstance(actions, list) or not actions:
            return None
        parts = cast(list[object], actions)
        if not all(isinstance(a, str) and a in OUTPUT_ACTIONS for a in parts):
            return None
        if parts != ["no-op"]:
            result[name] = "+".join(cast(list[str], parts))
    return result


def changes(plan: object) -> list[tuple[str, str]]:
    """Sorted (address, actions) for every change that is not a no-op or a read."""
    items = _items(plan)
    if items is None:
        root = _as_dict(plan)
        if root is None:
            label = UNPARSEABLE_PLAN
        elif root.get("errored"):
            label = PLAN_ERRORED
        elif _unsupported(root):
            label = PLAN_UNSUPPORTED
        else:
            label = UNPARSEABLE_PLAN
        return [(label, "unknown")]
    rows = [(i.address, i.label) for i in items if not i.is_noop]
    outputs = _output_changes(plan)
    if outputs is None:
        rows.append(("output.<unknown>", "unknown"))
    else:
        rows += [(f"output.{name}", label) for name, label in outputs.items()]
    return sorted(rows)


def fingerprint(plan: object) -> str:
    text = "\n".join(f"{address} {label}" for address, label in changes(plan))
    return hashlib.sha256(text.encode()).hexdigest()


def _is_unknown(value: object) -> bool:
    """True when any part of an `after_unknown` entry is marked unknown."""
    if value is True:
        return True
    if isinstance(value, dict):
        return any(_is_unknown(v) for v in cast(dict[str, object], value).values())
    if isinstance(value, list):
        return any(_is_unknown(v) for v in cast(list[object], value))
    return False


def _env_variables(
    environment: object, unknown: object
) -> tuple[set[str], set[str]] | None:
    """(known keys, keys whose value is unknown) of a Lambda `environment`.

    None means the shape isn't the plain "one block with a variables map" one,
    or the keys can't be known, so the caller must ask a human.
    """
    unknown_keys: set[str] = set()
    if _is_unknown(unknown):
        if not isinstance(unknown, list) or len(cast(list[object], unknown)) != 1:
            return None
        first = _as_dict(cast(list[object], unknown)[0])
        if first is None:
            return None
        if any(_is_unknown(v) for k, v in first.items() if k != "variables"):
            return None
        unk_vars = first.get("variables")
        if unk_vars is True:
            return None
        unk_map = _as_dict(unk_vars)
        if unk_map is None:
            return None
        unknown_keys = {k for k, v in unk_map.items() if _is_unknown(v)}
    if environment is None:
        return set(), unknown_keys
    if not isinstance(environment, list):
        return None
    blocks = cast(list[object], environment)
    if not blocks:
        return set(), unknown_keys
    block = _as_dict(blocks[0])
    if len(blocks) != 1 or block is None or set(block) - {"variables"}:
        return None
    variables = block.get("variables")
    if variables is None:
        return set(), unknown_keys
    mapping = _as_dict(variables)
    if mapping is None:
        return None
    return set(mapping), unknown_keys


def _same(a: object, b: object) -> bool:
    """Exact equality: JSON-wise, so 0 is not False and 1 is not 1.0."""
    if a is _MISSING or b is _MISSING:
        return a is b
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def _lambda_update_is_auto(change: dict[str, Any]) -> bool:
    before = _as_dict(change.get("before"))
    after = _as_dict(change.get("after"))
    if before is None or after is None:
        return False
    unknown_raw = change.get("after_unknown", {})
    unknown = _as_dict(unknown_raw)
    if unknown is None:
        return False
    keys = set(before) | set(after) | {k for k, v in unknown.items() if _is_unknown(v)}
    changed = {
        k
        for k in keys
        if _is_unknown(unknown.get(k)) or not _same(before.get(k, _MISSING), after.get(k, _MISSING))
    }
    # An update that shows no difference hides something; don't guess.
    if not changed or not changed <= AUTO_ATTRIBUTES:
        return False
    if "environment" not in changed:
        return True
    old = _env_variables(before.get("environment"), {})
    new = _env_variables(after.get("environment"), unknown.get("environment"))
    if old is None or new is None:
        return False
    return old[0] <= (new[0] | new[1])


def classify(plan: object) -> Verdict:
    items = _items(plan)
    if items is None:
        return "approve"
    outputs = _output_changes(plan)
    if outputs is None:
        return "approve"
    pending = [i for i in items if not i.is_noop]
    if not pending and not outputs:
        return "none"
    if _as_dict(plan) is not None and cast(dict[str, Any], plan).get("applyable") is False:
        return "approve"
    for item in pending:
        if not item.valid or item.markers or item.actions != ("update",):
            return "approve"
        if item.type != LAMBDA_TYPE or not _lambda_update_is_auto(item.change):
            return "approve"
    return "auto"


# --- redaction -------------------------------------------------------------

_PEM = re.compile(r"-----BEGIN [A-Z0-9 ]+-----.*?(?:-----END [A-Z0-9 ]+-----|\Z)", re.DOTALL)
_ARN_ACCOUNT = re.compile(r"(arn:aws[a-z-]*:[a-z0-9-]*:[a-z0-9-]*:)\d{12}(?=:)")
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")


def redact(text: str, account_id: str | None) -> str:
    text = _PEM.sub("[redacted PEM]", text)
    text = _ARN_ACCOUNT.sub(r"\1***", text)
    text = _EMAIL.sub("***@***", text)
    if account_id:
        text = text.replace(account_id, "***")
    return text


# --- CLI -------------------------------------------------------------------


def _cell(text: str) -> str:
    escaped = html.escape(text).replace("|", "&#124;").replace("`", "&#96;")
    account_id = os.environ.get("AWS_ACCOUNT_ID") or None
    return redact(escaped, account_id).replace("\r", " ").replace("\n", " ")


def summary_markdown(plan: object) -> str:
    rows = changes(plan)
    lines = [f"### Terraform plan: {len(rows)} change(s)", ""]
    if rows:
        lines += ["| Address | Actions |", "|---|---|"]
        lines += [f"| {_cell(address)} | {_cell(label)} |" for address, label in rows]
    return "\n".join(lines) + "\n"


def _classify_command() -> str:
    """The two output lines. Nothing is printed here, so a failure leaves no half answer."""
    raw = sys.stdin.read()
    try:
        plan: object = json.loads(raw)
    except ValueError:
        # Never equal to a later plan's fingerprint, so an approval can't carry over.
        verdict = "approve"
        digest = f"unparseable-{os.urandom(16).hex()}"
        plan = None
    else:
        verdict = classify(plan)
        digest = fingerprint(plan)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(summary_markdown(plan))
    return f"classification={verdict}\nfingerprint={digest}\n"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("classify", help="read a plan JSON on stdin, print outputs")
    redact_cmd = sub.add_parser("redact", help="scrub stdin to stdout")
    redact_cmd.add_argument("--account-id", default=None)
    args = parser.parse_args(argv)
    if args.command == "classify":
        try:
            sys.stdout.write(_classify_command())
        except Exception:
            # No traceback: it could echo the plan. A random fingerprint means this
            # verdict never matches an approved one.
            print("classify_plan: unexpected error; treating the plan as needing approval", file=sys.stderr)
            sys.stdout.write(f"classification=approve\nfingerprint=error-{os.urandom(16).hex()}\n")
    else:
        try:
            sys.stdout.write(redact(sys.stdin.read(), cast(str | None, args.account_id)))
        except Exception:
            print("classify_plan: unexpected error while redacting; output withheld", file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    main()
