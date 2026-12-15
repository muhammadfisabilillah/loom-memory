"""Ingest non-code notes into the Loom graph.

Fase 1-6: markdown only. Fase 7 adds the formats decisions actually
arrive in: plain-text transcripts/ticket exports (`.txt`), email
exports (`.eml`, stdlib parser), and PDFs (optional `pypdf` extra,
`pip install loom-context-graph[pdf]`). All become `Note` nodes with
the same LINKS_TO/MENTIONS linking as markdown.
"""

from __future__ import annotations

import argparse
import re
from email import policy
from email.parser import BytesParser
from pathlib import Path

from .db import connect
from .embed import embed_text, vector_call
from .schema import ensure_schema
from .util import SKIP_DIRS, node_id, relative_path

WIKILINK = re.compile(r"\[\[([^\]|#]+)(?:[#|][^\]]*)?\]\]")
HEADING = re.compile(r"^#\s+(.+)$", re.MULTILINE)
MAX_TEXT = 20_000
NOTE_SUFFIXES = {".md", ".txt", ".eml", ".pdf"}


def _note_title(text: str, path: Path) -> str:
    match = HEADING.search(text)
    return match.group(1).strip() if match else path.stem


def _read_eml(path: Path) -> tuple[str, str]:
    """(subject, plain-text body) from an .eml export."""
    msg = BytesParser(policy=policy.default).parsebytes(path.read_bytes())
    subject = str(msg.get("Subject") or path.stem).strip()
    body = ""
    try:
        if msg.is_multipart():
            part = msg.get_body(preferencelist=("plain",))
            body = part.get_content() if part else ""
        else:
            body = msg.get_content()
    except Exception:
        payload = msg.get_payload(decode=True) if not msg.is_multipart() else None
        body = payload.decode("utf-8", errors="replace") if payload else ""
    return subject or path.stem, str(body or "")


def _read_pdf(path: Path) -> tuple[str, str] | None:
    """(first-line title, text) via pypdf; None when unavailable/unreadable."""
    try:
        from pypdf import PdfReader
    except ImportError:
        return None
    try:
        pages = [(page.extract_text() or "") for page in PdfReader(str(path)).pages]
    except Exception:
        return None
    text = "\n".join(pages).strip()
    if not text:
        return None
    first = next((line.strip() for line in text.splitlines() if line.strip()), path.stem)
    return first[:120], text


def _read_note(path: Path) -> tuple[str, str] | None:
    """(title, text) for a supported note file; None = skip this file."""
    suffix = path.suffix.lower()
    if suffix == ".eml":
        return _read_eml(path)
    if suffix == ".pdf":
        return _read_pdf(path)
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    return _note_title(text, path), text


def _iter_notes(root: Path):
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in NOTE_SUFFIXES:
            continue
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
    stats = {"notes": 0, "links": 0, "mentions": 0, "unresolved": 0, "pruned": 0, "skipped": 0}

    db.execute("MERGE (p:Project {name: $name})", {"name": project_name})

    notes: dict[str, tuple[str, str]] = {}
    skipped: set[str] = set()
    for path in _iter_notes(root):
        rel = relative_path(path, root)
        read = _read_note(path)
        if read is None:  # e.g. PDF without the [pdf] extra — kept out of prune too
            skipped.add(rel)
            stats["skipped"] += 1
            continue
        title, text = read[0], read[1][:MAX_TEXT]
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
        for rel in stored - set(notes) - skipped:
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
