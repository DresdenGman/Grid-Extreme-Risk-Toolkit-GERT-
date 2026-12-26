"""The repo-root .env the setup guides ask for must reach the backend."""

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
