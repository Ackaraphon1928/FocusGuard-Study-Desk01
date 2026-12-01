"""Verify or explicitly install the pinned OpenMMLab RTMPose-t CPU export."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile

from ..config import configured_path, load_backend_env

_RELEASE = "rtmpose-t_simcc-body7_pt-body7_420e-256x192-026a1439_20230504"
MODEL_URL = f"https://download.openmmlab.com/mmpose/v1/projects/rtmposev1/onnx_sdk/{_RELEASE}.zip"
ARCHIVE_SHA256 = "937003a70832d9cc34ea16927f504792f3133e92dda1b9c626236bbbe9e805cb"
MODEL_SHA256 = "a6c2f6a3896a4d51131d14d7a80a3d08b50f559af5a58a45d5b098aef510a70f"
_ARCHIVE_MEMBER = f"20230831/rtmpose_onnx/{_RELEASE}/end2end.onnx"
DEFAULT_MODEL = Path(__file__).with_name("models") / "rtmpose_t.onnx"


def _verify(path: Path, expected: str) -> Path:
    with path.open("rb") as source:
        actual = hashlib.file_digest(source, "sha256").hexdigest()
    if actual != expected:
        raise ValueError(f"RTMPose SHA256 mismatch: {path}")
    return path


def ensure_rtmpose_model(path: Path | None = None, *, download: bool = False) -> Path:
    target = (path or configured_path("RTMPOSE_MODEL") or DEFAULT_MODEL).expanduser().resolve()
    if target.is_file():
        return _verify(target, MODEL_SHA256)
    if not download:
        raise FileNotFoundError(
            f"Missing RTMPose model: {target}. Run python -m backend.vision.rtmpose_model --download."
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="rtmpose-", dir=target.parent) as directory:
        archive = Path(directory) / "model.zip"
        model = Path(directory) / "rtmpose.onnx"
        with urlopen(MODEL_URL, timeout=60) as source, archive.open("wb") as output:
            shutil.copyfileobj(source, output)
        _verify(archive, ARCHIVE_SHA256)
        with ZipFile(archive) as package, package.open(_ARCHIVE_MEMBER) as source, model.open("wb") as output:
            shutil.copyfileobj(source, output)
        _verify(model, MODEL_SHA256)
        model.replace(target)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="Install the pinned model when missing.")
    parser.add_argument("--model", type=Path, help="Override RTMPOSE_MODEL.")
    args = parser.parse_args()
    load_backend_env()
    model = ensure_rtmpose_model(args.model, download=args.download)
    print(f"Verified RTMPose model: {model}\nSHA256 {MODEL_SHA256}")


if __name__ == "__main__":
    main()
