"""Keep the test suite isolated from a developer's local repository-root .env."""

import os
from pathlib import Path

os.environ.setdefault(
    "GERT_DOTENV_PATH", str(Path(__file__).with_name(".pytest-no-dotenv"))
)
