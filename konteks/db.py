"""Relate store connection helpers."""

from __future__ import annotations

from pathlib import Path

import relate

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STORE = PROJECT_ROOT / "data" / "konteks.rl"


def resolve_store(store: str | Path | None = None) -> Path:
    """Return the store path, creating its parent directory."""
    path = Path(store) if store else DEFAULT_STORE
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def connect(store: str | Path | None = None):
    """Open (or create) the Relate store."""
    return relate.connect(str(resolve_store(store)))
