"""Gateway environment and data paths within the Pi project."""
import os
from pathlib import Path

from dotenv import load_dotenv


PROJECT_DIR = Path(__file__).resolve().parent


def load_environment() -> None:
    load_dotenv(PROJECT_DIR / ".env")


def configured_path(name: str, default: str) -> Path:
    path = Path(os.getenv(name) or default).expanduser()
    # Existing gateway .env files used paths relative to the repository root.
    if not path.is_absolute() and path.parts[:1] == (PROJECT_DIR.name,):
        path = Path(*path.parts[1:])
    return PROJECT_DIR / path
