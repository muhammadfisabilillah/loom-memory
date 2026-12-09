"""Relate store connection helpers."""

from __future__ import annotations

from pathlib import Path

import relate

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STORE = PROJECT_ROOT / "data" / "loom.rl"


def resolve_store(store: str | Path | None = None) -> Path:
    """Return the store path, creating its parent directory."""
    path = Path(store) if store else DEFAULT_STORE
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def connect(store: str | Path | None = None):
    """Open (or create) the Relate store, honouring `--store`/`LOOM_STORE`.

    An explicit `source` argument wins; otherwise `loom.store.resolve_store`
    decides (env var, nearest `.loom/loom.rl`, then the demo store).
    """
    if store is None:
        from .store import resolve_store as _resolve

        return relate.connect(str(_resolve()))
    return relate.connect(str(resolve_store(store)))


def connect_path(store: str | Path | None = None) -> Path:
    """Return the store path `connect(store)` would open, without opening it."""
    if store is None:
        from .store import resolve_store as _resolve

        return _resolve()
    return resolve_store(store)
