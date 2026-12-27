"""The repo-root .env the setup guides ask for must reach the backend."""

import os
import subprocess
import sys
from pathlib import Path

from env_file import load_env_file, parse_env_file


def test_value_comes_from_the_file(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("APP_ENV=production\nPORT=9123\n# a comment\n\nMODEL_BACKEND=stub\n")
    environ = {}
    assert load_env_file(env_file, environ) is True
    assert environ == {
        "APP_ENV": "production",
        "PORT": "9123",
        "MODEL_BACKEND": "stub",
    }


def test_real_environment_variable_wins(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("APP_ENV=production\nPORT=9123\n")
    environ = {"APP_ENV": "test"}
    assert load_env_file(env_file, environ) is True
    assert environ == {"APP_ENV": "test", "PORT": "9123"}


def test_missing_file_is_not_an_error(tmp_path):
    environ = {"APP_ENV": "test"}
    assert load_env_file(tmp_path / ".env", environ) is False
    assert environ == {"APP_ENV": "test"}


def test_quoted_export_and_inline_comment_forms(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        'export HOST="127.0.0.1"\n'
        "ALLOWED_ORIGINS='http://localhost:3000'\n"
        "PORT=9123 # the port\n"
        "not a setting\n"
        "=no-key\n"
    )
    assert parse_env_file(env_file) == {
        "HOST": "127.0.0.1",
        "ALLOWED_ORIGINS": "http://localhost:3000",
        "PORT": "9123",
    }


def test_standalone_adapter_reads_credentials_from_env_file(tmp_path):
    # docs/REAL_DATA_SETUP.md builds the adapter through data.factory without
    # importing api.config, so the .env load must happen on that path too.
    env_file = tmp_path / ".env"
    env_file.write_text(
        "ERCOT_API_USERNAME=user@example.com\n"
        "ERCOT_API_PASSWORD=secret\n"
        "ERCOT_API_SUBSCRIPTION_KEY=key\n"
    )
    environ = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("ERCOT_API_")
    }
    environ["GERT_ENV_FILE"] = str(env_file)
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from data.factory import get_data_adapter; "
            "print(get_data_adapter('ERCOT').official_api_configured)",
        ],
        cwd=Path(__file__).resolve().parent.parent,
        env=environ,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "True"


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
    "GERT_ENV_FILE",
}


def _run_with_env(script: str, **env_overrides: str) -> str:
    env = {key: value for key, value in os.environ.items() if key not in _CLEARED_ENV}
    env["PYTHONPATH"] = str(ROOT)
    env.update(env_overrides)
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def test_env_file_supplies_settings_before_config_modules_load(tmp_path):
    env_file = tmp_path / ".env"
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
    assert _run_with_env(script, GERT_ENV_FILE=str(env_file)) == (
        "test stub 9123 https://example.test sqlite:///./from-env.db 1234.5"
    )


def test_real_environment_wins_over_env_file_for_settings_modules(tmp_path):
    env_file = tmp_path / ".env"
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
    assert _run_with_env(
        script,
        GERT_ENV_FILE=str(env_file),
        APP_ENV="production",
        MODEL_BACKEND="stub",
        PORT="9999",
        VOLL_PRICE="9000",
    ) == "production stub 9999 9000.0"


def test_missing_env_file_uses_defaults(tmp_path):
    script = (
        "from api.config import config\n"
        "print(config.app_env, config.model_backend, config.port)\n"
    )
    assert _run_with_env(
        script, GERT_ENV_FILE=str(tmp_path / "missing.env")
    ) == "development stub 8000"
