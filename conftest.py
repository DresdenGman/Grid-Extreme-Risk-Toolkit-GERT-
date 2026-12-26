"""Keep the test suite independent of a developer's own ``.env`` file."""

import os

# Empty means "load no env file" (see env_file.load_env_file). Set before any
# test module imports the backend settings, which read the environment at
# import time. An explicitly set value is left alone.
os.environ.setdefault("GERT_ENV_FILE", "")
