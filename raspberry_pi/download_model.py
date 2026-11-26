"""Fetch the versioned official model once; runtime needs no model download."""
from __future__ import annotations

import argparse
import hashlib
import io
import zipfile
from pathlib import Path
from urllib.request import urlopen

from backend.vision.model import MODEL_SHA256, MODEL_URL

from .config import configured_path, load_environment


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Override POSE_MODEL from the gateway environment")
    parser.add_argument("--sha256", default=MODEL_SHA256, help="Expected SHA256; defaults to the reviewed version-1 lite model")
    args = parser.parse_args()
    load_environment()
    path = args.output or configured_path("POSE_MODEL", "models/pose_landmarker_lite.task")
    if path.exists():
        data = path.read_bytes()
    else:
        with urlopen(MODEL_URL, timeout=60) as response:
            data = response.read(20_000_000)
    digest = hashlib.sha256(data).hexdigest()
    if len(data) < 1_000_000 or not zipfile.is_zipfile(io.BytesIO(data)):
        raise SystemExit("Unexpected model artifact; refusing to write")
    if args.sha256 and digest != args.sha256.lower():
        raise SystemExit("SHA256 mismatch; refusing to write")
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_bytes(data)
    print(f"Model: {path}\nSource: {MODEL_URL}\nSHA256: {digest}")


if __name__ == "__main__":
    main()
