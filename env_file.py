"""Load the repo-root ``.env`` file the setup guides tell people to create.

The backend reads its settings from the environment at import time
(``api.config``, ``db.connection``, ``risk.config``, ``data.ercot``), so each
of those modules
calls :func:`load_env_file` before reading anything. The load happens once,
real environment variables always win over the file, and a missing file is
not an error. Set ``GERT_ENV_FILE`` to another path to load that file
instead, or to an empty value to load nothing (the test suite does this, so
a developer's own ``.env`` never leaks into a test run).
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import MutableMapping, Optional, Union

_REPO_ROOT = Path(__file__).resolve().parent
_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_loaded = False


def parse_env_file(path: Union[str, Path]) -> dict:
    """Return the ``KEY=value`` pairs in *path*; a missing file gives ``{}``."""
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except OSError:
        return {}
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, separator, value = line.partition("=")
        key = key.strip()
        if not separator or not _KEY.match(key):
            continue
        value = value.strip()
        if value[:1] in ("'", '"') and value.find(value[0], 1) != -1:
            quote = value[0]
            value = value[1:value.find(quote, 1)]
            if quote == '"':
                value = value.replace("\\n", "\n").replace("\\r", "\r")
        else:
            # An unquoted value ends at a comment introduced by " #".
            value = value.split(" #", 1)[0].strip()
        values[key] = value
    return values


def load_env_file(
    path: Optional[Union[str, Path]] = None,
    environ: Optional[MutableMapping] = None,
) -> bool:
    """Load *path* (default: the repo-root ``.env``) into *environ*.

    Existing entries are never overwritten, so a real environment variable
    wins over the file. The default file is loaded at most once per process.
    Returns True when a file was read.
    """
    global _loaded
    if environ is None:
        environ = os.environ
    if path is None:
        if _loaded:
            return False
        _loaded = True
        override = environ.get("GERT_ENV_FILE")
        if override is not None:
            if not override.strip():
                return False
            path = override
        else:
            path = _REPO_ROOT / ".env"
    if not Path(path).is_file():
        return False
    for key, value in parse_env_file(path).items():
        environ.setdefault(key, value)
    return True
