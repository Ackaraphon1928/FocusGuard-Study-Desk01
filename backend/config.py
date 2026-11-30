"""Filesystem and dotenv settings for the local API."""

import os
import re
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


BACKEND_DIR = Path(__file__).resolve().parent


def load_backend_env() -> None:
    load_dotenv(BACKEND_DIR / ".env", override=False)


def path_from_backend(value: str) -> Path:
    path = Path(value).expanduser()
    return BACKEND_DIR / path


def configured_path(name: str, default: Path | None = None) -> Path | None:
    value = os.getenv(name)
    return path_from_backend(value) if value else default


def posture_model_name() -> str:
    """The local posture model to construct; unknown names are rejected by the registry."""
    name = (os.getenv("POSTURE_MODEL") or "desk_camera").strip().lower()
    # Upgrade existing Pi configuration to the adapted classifier.
    return "desk_camera" if name in ("", "mediapipe") else name


def database_path() -> str | Path:
    value = os.getenv("FOCUSGUARD_DB")
    if value == ":memory:":
        return value
    return path_from_backend(value or "data/focusguard.sqlite3")


def parentsense_enabled() -> bool:
    """Whether the ParentSense assignment API is mounted (off by default)."""
    return os.getenv("PARENTSENSE_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}


def parentsense_dev() -> bool:
    """Development build: the simulator may feed assignments (off by default)."""
    return os.getenv("PARENTSENSE_DEV", "false").strip().lower() in {"1", "true", "yes", "on"}


def parentsense_fixture() -> Path | None:
    """JSON file of demo assignments loaded at start, relative to the working directory."""
    value = os.getenv("PARENTSENSE_ASSIGNMENTS_FIXTURE", "").strip()
    return Path(value).expanduser() if value else None


@dataclass(frozen=True)
class ParentSenseCloudConfig:
    thing_id: str
    endpoint: str
    cert_dir: Path


def parentsense_cloud_config() -> ParentSenseCloudConfig | None:
    if os.getenv("PARENTSENSE_CLOUD_ENABLED", "").strip().lower() not in {"1", "true", "yes", "on"}:
        return None
    thing_id = os.getenv("PARENTSENSE_THING_NAME", "").strip()
    endpoint = os.getenv("PARENTSENSE_IOT_ENDPOINT", "").strip()
    if not re.fullmatch(r"[A-Za-z0-9:_-]{1,128}", thing_id):
        raise ValueError("PARENTSENSE_THING_NAME must be an IoT Thing name")
    if not re.fullmatch(r"[A-Za-z0-9.-]+", endpoint):
        raise ValueError("PARENTSENSE_IOT_ENDPOINT must be a hostname")
    cert_dir = configured_path("PARENTSENSE_CERT_DIR", Path("/etc/parentsense"))
    assert cert_dir is not None
    return ParentSenseCloudConfig(thing_id, endpoint, cert_dir)
