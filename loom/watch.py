"""`loom watch`: keep the graph fresh while you work.

Stdlib-only polling watcher (no `watchdog` dependency): snapshot source
files + notes as (mtime_ns, size), diff against the previous snapshot, wait
for a quiet debounce window, then re-ingest only the changed repo files and
reconcile notes. One Relate connection in the main thread throughout.
"""

from __future__ import annotations

import time
from pathlib import Path

from .ingest_notes import _iter_notes, ingest_notes
from .ingest_repo import ingest_repo
from .status import touch_last_ingest
from .util import SKIP_DIRS, iter_source_files, relative_path


def snapshot(root: str | Path) -> dict[str, tuple[int, int]]:
    """Map relative path -> (mtime_ns, size) for source files and notes."""
    root = Path(root).resolve()
    snap: dict[str, tuple[int, int]] = {}
    for path in iter_source_files(root):
        st = path.stat()
        snap[relative_path(path, root)] = (st.st_mtime_ns, st.st_size)
    for path in _iter_notes(root):
        rel = relative_path(path, root)
        if rel not in snap:
            st = path.stat()
            snap[rel] = (st.st_mtime_ns, st.st_size)
    return snap


def diff_snapshots(old: dict, new: dict) -> tuple[set[str], set[str]]:
    """Return (changed_or_new, deleted) relative paths between snapshots."""
    changed = {rel for rel, sig in new.items() if old.get(rel) != sig}
    deleted = set(old) - set(new)
    return changed, deleted


def _is_note(rel: str) -> bool:
    return rel.lower().endswith(".md")


def run_watch(db, root: str | Path = ".", project_name: str | None = None,
              interval: float = 1.0, debounce: float = 1.5,
              max_cycles: int | None = None, on_ingest=None) -> None:
    """Poll until Ctrl-C (or `max_cycles` ingest batches in tests)."""
    root_path = Path(root).resolve()
    project = project_name or root_path.name
    print(f"watching {root_path} (project: {project}) — Ctrl-C to stop", flush=True)
    current = snapshot(root_path)
    cycles = 0
    try:
        while max_cycles is None or cycles < max_cycles:
            time.sleep(interval)
            latest = snapshot(root_path)
            changed, deleted = diff_snapshots(current, latest)
            if not changed and not deleted:
                continue

            # Debounce: wait until the tree is quiet for `debounce` seconds.
            while True:
                time.sleep(debounce)
                settled = snapshot(root_path)
                if settled == latest:
                    break
                latest = settled
            changed, deleted = diff_snapshots(current, latest)
            current = latest

            repo_changed = {rel for rel in changed if not _is_note(rel)}
            result = ingest_repo(db, root_path, project, only=repo_changed, prune=True)
            notes = ingest_notes(db, root_path, project, prune=True)
            touch_last_ingest(db, project)
            cycles += 1
            summary = {
                "changed": sorted(changed), "deleted": sorted(deleted),
                "repo": result, "notes": notes,
            }
            print(
                f"[{time.strftime('%H:%M:%S')}] ingested {len(changed)} changed, "
                f"{len(deleted)} deleted, {result['pruned']} pruned, "
                f"{result['renamed']} renamed",
                flush=True,
            )
            if on_ingest is not None:
                on_ingest(summary)
    except KeyboardInterrupt:
        print("\nstopped.")
