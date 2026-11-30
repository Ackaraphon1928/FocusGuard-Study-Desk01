"""Export one JSON Schema file per top-level contract model.

Dev tool: run ``python -m parentsense_contracts.export <out_dir>``. This is the only
module in the package that does file I/O; the models never import it.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from pydantic import BaseModel

from parentsense_contracts.activity import Verdict
from parentsense_contracts.assignment import Assignment
from parentsense_contracts.cmd import Command, CommandAck
from parentsense_contracts.evidence import EvidencePhoto
from parentsense_contracts.family import FamilyRules
from parentsense_contracts.handin import HandinVerdict
from parentsense_contracts.ledger import WindowSummary
from parentsense_contracts.mqtt import (
    ActivityMessage,
    AssignmentMessage,
    ChairMessage,
    EnvironmentMessage,
    HandinResultMessage,
    HealthMessage,
    PostureMessage,
    SessionMessage,
)
from parentsense_contracts.shadow import (
    AssignmentsDesired,
    AssignmentsReported,
    SettingsDesired,
    SettingsReported,
)

MODELS: tuple[type[BaseModel], ...] = (
    Assignment,
    WindowSummary,
    Verdict,
    FamilyRules,
    SettingsDesired,
    SettingsReported,
    AssignmentsDesired,
    AssignmentsReported,
    Command,
    CommandAck,
    HandinVerdict,
    EvidencePhoto,
    ChairMessage,
    EnvironmentMessage,
    PostureMessage,
    ActivityMessage,
    AssignmentMessage,
    SessionMessage,
    HealthMessage,
    HandinResultMessage,
)


def export(out_dir: Path) -> list[Path]:
    """Write ``<ModelName>.schema.json`` for every model in ``MODELS``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for model in MODELS:
        text = json.dumps(model.model_json_schema(), indent=2, sort_keys=True) + "\n"
        path = out_dir / f"{model.__name__}.schema.json"
        _ = path.write_bytes(text.encode("utf-8"))
        written.append(path)
    return written


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: python -m parentsense_contracts.export <out_dir>", file=sys.stderr)
        return 2
    for path in export(Path(argv[0])):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
