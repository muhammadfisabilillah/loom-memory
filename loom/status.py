"""Freshness status: counts, last ingest time, and pending disk changes."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from .util import iter_source_files, relative_path


def touch_last_ingest(db, project_name: str) -> None:
    """Stamp the Project node with the time of the latest ingest."""
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    db.execute(
        "MATCH (p:Project {name: $name}) SET p.last_ingest_at = $stamp",
        {"name": project_name, "stamp": stamp},
    )


def _counts(db) -> dict:
    return {
        row["label"]: row["n"]
        for row in db.execute("MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n ORDER BY label")
    }


def _pending_changes(db, root: Path) -> dict:
    """Compare disk against the graph: new / modified / deleted source files."""
    stored = {
        row["path"]: row["mtime"]
        for row in db.execute("MATCH (f:File) RETURN f.path AS path, f.mtime AS mtime")
    }
    on_disk: dict[str, int] = {}
    for path in iter_source_files(root):
        on_disk[relative_path(path, root)] = path.stat().st_mtime_ns

    new = sorted(set(on_disk) - set(stored))
    modified = sorted(
        rel for rel in set(on_disk) & set(stored)
        if stored[rel] is not None and stored[rel] != on_disk[rel]
    )
    deleted = sorted(set(stored) - set(on_disk))
    return {"new": new, "modified": modified, "deleted": deleted}


def get_status(db, root: str | Path = ".", project_name: str | None = None) -> dict:
    """Full status snapshot for the CLI and the web API."""
    root = Path(root).resolve()
    last_ingest_at = None
    if project_name:
        rows = list(db.execute(
            "MATCH (p:Project {name: $name}) RETURN p.last_ingest_at AS at",
            {"name": project_name},
        ))
        if rows:
            last_ingest_at = rows[0]["at"]
    else:
        rows = list(db.execute(
            "MATCH (p:Project) WHERE p.last_ingest_at IS NOT NULL "
            "RETURN p.last_ingest_at AS at ORDER BY p.last_ingest_at DESC LIMIT 1"
        ))
        if rows:
            last_ingest_at = rows[0]["at"]

    pending = _pending_changes(db, root)
    return {
        "counts": _counts(db),
        "last_ingest_at": last_ingest_at,
        "pending": pending,
        "pending_total": sum(len(v) for v in pending.values()),
    }
