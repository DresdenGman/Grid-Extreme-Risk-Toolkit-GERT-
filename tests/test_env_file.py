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
