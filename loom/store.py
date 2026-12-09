"""Resolve which Relate store to open.

Precedence, highest first:

1. An explicit path (`--store` on the CLI).
2. The `LOOM_STORE` environment variable (used by `loom ui` to hand the
   active store to the FastAPI app).
3. The nearest `.loom/loom.rl` found from the current directory upwards,
   which is what `loom init` creates in a user's project.
4. A `data/loom.rl` found from the current directory upwards, so running
   from the Loom repo uses its demo store.
5. `.loom/loom.rl` in the current directory, created on first write.

The default is never derived from the package location: an installed copy
lives inside site-packages, which is not the user's project.
"""

from __future__ import annotations

import os
from pathlib import Path

STORE_ENV = "LOOM_STORE"
STORE_DIR = ".loom"
STORE_FILE = "loom.rl"
DEMO_DIR = "data"


def _walk_up(start: str | Path | None, relative: Path) -> Path | None:
    """Return the nearest `relative` path walking up from `start`, if any."""
    current = Path(start or Path.cwd()).resolve()
    for folder in (current, *current.parents):
        candidate = folder / relative
        if candidate.is_file():
            return candidate
    return None


def project_store(start: str | Path | None = None) -> Path | None:
    """Return the nearest `.loom/loom.rl` walking up from `start`, if any."""
    return _walk_up(start, Path(STORE_DIR) / STORE_FILE)


def demo_store(start: str | Path | None = None) -> Path | None:
    """Return the nearest demo `data/loom.rl` walking up from `start`, if any."""
    return _walk_up(start, Path(DEMO_DIR) / STORE_FILE)


def resolve_store(store: str | Path | None = None, start: str | Path | None = None) -> Path:
    """Pick the store to open, creating its parent directory."""
    if store:
        path = Path(store)
    elif os.environ.get(STORE_ENV):
        path = Path(os.environ[STORE_ENV])
    else:
        path = (
            project_store(start)
            or demo_store(start)
            or Path(start or Path.cwd()).resolve() / STORE_DIR / STORE_FILE
        )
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
