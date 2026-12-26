"""Load repository-root environment variables before settings modules read them."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent
_DEFAULT_ENV_FILE = REPO_ROOT / ".env"


def env_file() -> Path | None:
    """Return the .env path to load, or None when loading is disabled."""
    override = os.environ.get("GERT_DOTENV_PATH")
    if override is None:
        return _DEFAULT_ENV_FILE
    override = override.strip()
    return Path(override) if override else None


def load_project_env(path: Path | str | None = None) -> bool:
    """Load .env values without overriding variables already in the environment."""
    target = env_file() if path is None else Path(path)
    if target is None or not target.is_file():
        return False
    return load_dotenv(dotenv_path=target, override=False)


load_project_env()
