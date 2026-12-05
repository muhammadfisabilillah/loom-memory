"""Command line interface for Konteks."""

from __future__ import annotations

import argparse

from .context import context_for
from .db import connect
from .ingest_notes import ingest_notes
from .ingest_repo import ingest_repo
from .memory import remember
from .schema import ensure_schema


def _ingest(args) -> None:
    db = connect(args.store)
    ensure_schema(db)
    repo = ingest_repo(db, args.root, args.project)
    notes = ingest_notes(db, args.root, args.project)
    print(
        f"ingested {repo['files']} files, {repo['symbols']} symbols, "
        f"{repo['imports']} imports, {notes['notes']} notes, {notes['mentions']} mentions"
    )


def _remember(args) -> None:
    db = connect(args.store)
    ensure_schema(db)
    result = remember(db, args.text, args.about, args.source, args.project)
    print(f"remembered {result['id']} ({result['node']} nodes, {result['topic']} topics)")


def _context(args) -> None:
    db = connect(args.store)
    rows = context_for(db, args.key, args.depth, args.limit)
    if not rows:
        print(f"no context found for {args.key!r}")
        return
    print(f"context for {args.key}:")
    for row in rows:
        label = str(row["label"]).replace("\n", " ")
        if len(label) > 90:
            label = label[:87] + "..."
        via = " > ".join(row["via"]) if row.get("via") else ""
        print(f"  {row['distance']}  {row['kind']:<8} {label}  [{via}]")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="konteks", description="Connected context for coding agents.")
    parser.add_argument("--store", default=None, help="Relate store path (default: data/konteks.rl)")
    sub = parser.add_subparsers(dest="command", required=True)

    ingest = sub.add_parser("ingest", help="ingest code and notes")
    ingest.add_argument("root", nargs="?", default=".")
    ingest.add_argument("--project", default=None)
    ingest.set_defaults(func=_ingest)

    mem = sub.add_parser("remember", help="store a memory")
    mem.add_argument("text")
    mem.add_argument("--about", action="append", default=[])
    mem.add_argument("--source", default="cli")
    mem.add_argument("--project", default=None)
    mem.set_defaults(func=_remember)

    ctx = sub.add_parser("context", help="show context connected to a file or symbol")
    ctx.add_argument("key")
    ctx.add_argument("--depth", type=int, default=3)
    ctx.add_argument("--limit", type=int, default=40)
    ctx.set_defaults(func=_context)

    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
