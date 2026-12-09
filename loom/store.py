"""Resolve which Relate store to open.

Precedence, highest first:

1. An explicit path (`--store` on the CLI).
2. The `LOOM_STORE` environment variable (used by `loom ui` to hand the
   active store to the FastAPI app).
3. The nearest `.loom/loom.rl` found from the current directory upwards,
   which is what `loom init` creates in a user's project.
4. The bundled demo store at `<repo>/data/loom.rl`.
"""

from __future__ import annotations

import os
from pathlib import Path

from .db import DEFAULT_STORE

STORE_ENV = "LOOM_STORE"
STORE_DIR = ".loom"
STORE_FILE = "loom.rl"


def project_store(start: str | Path | None = None) -> Path | None:
    """Return the nearest `.loom/loom.rl` walking up from `start`, if any."""
    current = Path(start or Path.cwd()).resolve()
    for folder in (current, *current.parents):
        candidate = folder / STORE_DIR / STORE_FILE
        if candidate.is_file():
            return candidate
    return None


def resolve_store(store: str | Path | None = None, start: str | Path | None = None) -> Path:
    """Pick the store to open, creating its parent directory."""
    if store:
        path = Path(store)
    elif os.environ.get(STORE_ENV):
        path = Path(os.environ[STORE_ENV])
    else:
        path = project_store(start) or DEFAULT_STORE
    path = path.expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def init_store(directory: str | Path = ".") -> Path:
    """Create an empty `.loom/loom.rl` store in `directory` and return its path."""
    import relate

    target = Path(directory).resolve() / STORE_DIR / STORE_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.is_file():
        relate.connect(str(target)).close()
    return target
