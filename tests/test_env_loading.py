"""Repository-root .env loading for backend settings."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_CLEARED_ENV = {
    "APP_ENV",
    "MODEL_BACKEND",
    "MODEL_ARTIFACT_DIR",
    "PORT",
    "DATABASE_URL",
    "ALLOWED_ORIGINS",
    "VOLL_PRICE",
    "RISK_EXTREME_THRESHOLD",
    "GERT_DOTENV_PATH",
}


def _run(script: str, **env_overrides: str) -> str:
    env = {key: value for key, value in os.environ.items() if key not in _CLEARED_ENV}
    env["PYTHONPATH"] = str(ROOT)
    env.update(env_overrides)
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def test_env_file_supplies_settings_before_config_modules_load(tmp_path: Path) -> None:
    env_file = tmp_path / "gert.env"
    env_file.write_text(
        "APP_ENV=test\n"
        "MODEL_BACKEND=stub\n"
        "PORT=9123\n"
        "ALLOWED_ORIGINS=https://example.test\n"
        "DATABASE_URL=sqlite:///./from-env.db\n"
        "VOLL_PRICE=1234.5\n",
        encoding="utf-8",
    )
    script = (
        "from api.config import config\n"
        "from db.connection import DATABASE_URL\n"
        "from risk.config import VOLL_PRICE\n"
        "print(config.app_env, config.model_backend, config.port, "
        "config.allowed_origins[0], DATABASE_URL, VOLL_PRICE)\n"
    )
    assert _run(script, GERT_DOTENV_PATH=str(env_file)) == (
        "test stub 9123 https://example.test sqlite:///./from-env.db 1234.5"
    )


def test_real_environment_wins_over_env_file(tmp_path: Path) -> None:
    env_file = tmp_path / "gert.env"
    env_file.write_text(
        "APP_ENV=nonsense\n"
        "MODEL_BACKEND=real\n"
        "PORT=9123\n"
        "VOLL_PRICE=1\n",
        encoding="utf-8",
    )
    script = (
        "from api.config import config\n"
        "from risk.config import VOLL_PRICE\n"
        "print(config.app_env, config.model_backend, config.port, VOLL_PRICE)\n"
    )
    assert _run(
        script,
        GERT_DOTENV_PATH=str(env_file),
        APP_ENV="production",
        MODEL_BACKEND="stub",
        PORT="9999",
        VOLL_PRICE="9000",
    ) == "production stub 9999 9000.0"


def test_missing_env_file_uses_defaults(tmp_path: Path) -> None:
    script = (
        "from api.config import config\n"
        "print(config.app_env, config.model_backend, config.port)\n"
    )
    assert _run(
        script, GERT_DOTENV_PATH=str(tmp_path / "missing.env")
    ) == "development stub 8000"


def test_default_env_path_is_the_repository_root() -> None:
    script = "import env_loader; print(env_loader.env_file())"
    assert Path(_run(script)) == ROOT / ".env"
