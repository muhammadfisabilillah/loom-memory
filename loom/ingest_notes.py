"""Ingest markdown notes into the Loom graph."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from .db import connect
from .embed import embed_text, vector_call
from .schema import ensure_schema
from .util import SKIP_DIRS, node_id, relative_path

WIKILINK = re.compile(r"\[\[([^\]|#]+)(?:[#|][^\]]*)?\]\]")
HEADING = re.compile(r"^#\s+(.+)$", re.MULTILINE)
MAX_TEXT = 20_000


def _note_title(text: str, path: Path) -> str:
    match = HEADING.search(text)
    return match.group(1).strip() if match else path.stem


def _iter_notes(root: Path):
    for path in sorted(root.rglob("*.md")):
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        yield path


def _clear_outgoing(db, rel: str) -> None:
    """Drop a note's stale LINKS_TO/MENTIONS before re-adding current ones."""
    db.execute("MATCH (n:Note {path: $path})-[r:LINKS_TO]->() DELETE r", {"path": rel})
    db.execute("MATCH (n:Note {path: $path})-[r:MENTIONS]->() DELETE r", {"path": rel})


def ingest_notes(db, root: str | Path = ".", project_name: str | None = None,
                 prune: bool = True) -> dict:
    """Create Note nodes, LINKS_TO between notes, and MENTIONS to code.

    With `prune`, Note nodes whose files vanished from disk are removed.
    """
    root = Path(root).resolve()
    project_name = project_name or root.name
    stats = {"notes": 0, "links": 0, "mentions": 0, "unresolved": 0, "pruned": 0}

    db.execute("MERGE (p:Project {name: $name})", {"name": project_name})

    notes: dict[str, tuple[str, str]] = {}
    for path in _iter_notes(root):
        rel = relative_path(path, root)
        text = path.read_text(encoding="utf-8-sig", errors="replace")[:MAX_TEXT]
        title = _note_title(text, path)
        notes[rel] = (title, text)
        vector = embed_text(text[:4000])
        db.execute(
            "MATCH (p:Project {name: $project}) "
            "MERGE (n:Note {id: $id}) "
            "SET n.title = $title, n.path = $path, n.text = $text, "
            f"n.embedding = {vector_call(len(vector))} "
            "MERGE (p)-[:CONTAINS]->(n)",
            {
                "project": project_name,
                "id": node_id("Note", rel),
                "title": title,
                "path": rel,
                "text": text,
                "embedding": vector,
            },
        )
        stats["notes"] += 1

    if prune:
        stored = {row["path"] for row in db.execute("MATCH (n:Note) RETURN n.path AS path")}
        for rel in stored - set(notes):
            db.execute("MATCH (n:Note {path: $path}) DETACH DELETE n", {"path": rel})
            stats["pruned"] += 1

    by_name: dict[str, str] = {}
    for rel, (title, _) in notes.items():
        by_name.setdefault(title.lower(), rel)
        by_name.setdefault(Path(rel).stem.lower(), rel)

    for rel in notes:
        _clear_outgoing(db, rel)

    for rel, (_, text) in notes.items():
        for raw in WIKILINK.findall(text):
            target_name = raw.strip().removesuffix(".md")
            target = by_name.get(target_name.lower())
            if target is None or target == rel:
                stats["unresolved"] += 1
                continue
            db.execute(
                "MATCH (a:Note {path: $src}), (b:Note {path: $dst}) "
                "MERGE (a)-[:LINKS_TO]->(b)",
                {"src": rel, "dst": target},
            )
            stats["links"] += 1

    files = [row["path"] for row in db.execute("MATCH (f:File) RETURN f.path AS path")]
    for rel, (_, text) in notes.items():
        for file_path in files:
            if file_path in text:
                db.execute(
                    "MATCH (n:Note {path: $note}), (f:File {path: $file}) "
                    "MERGE (n)-[:MENTIONS]->(f)",
                    {"note": rel, "file": file_path},
                )
                stats["mentions"] += 1

    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest markdown notes into Loom.")
    parser.add_argument("root", nargs="?", default=".", help="repository root")
    parser.add_argument("--project", default=None, help="project name")
    args = parser.parse_args()

    db = connect()
    ensure_schema(db)
    stats = ingest_notes(db, args.root, args.project)
    print(
        f"ingested {stats['notes']} notes, {stats['links']} note links, "
        f"{stats['mentions']} mentions ({stats['unresolved']} unresolved wikilinks)"
    )


if __name__ == "__main__":
    main()
