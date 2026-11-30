"""Export the Pi HTTP API schema without starting the server or hardware."""

import argparse
import json
import os
from pathlib import Path

from .main import create_app


def export(path: Path) -> None:
    """Write the deterministic OpenAPI document as UTF-8 JSON."""
    previous = os.environ.get("HARDWARE_PROFILE")
    os.environ["HARDWARE_PROFILE"] = "none"
    try:
        application = create_app(db_path=":memory:", mode="demo", background=False, parentsense=True)
        schema = application.openapi()
    finally:
        if previous is None:
            os.environ.pop("HARDWARE_PROFILE", None)
        else:
            os.environ["HARDWARE_PROFILE"] = previous
    path.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    export(parser.parse_args().output)


if __name__ == "__main__":
    main()
