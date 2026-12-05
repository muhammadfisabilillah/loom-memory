"""Command line interface for Loom."""

from __future__ import annotations

import argparse
import json

from .context import context_for
from .db import connect
from .ingest_notes import ingest_notes
from .ingest_repo import ingest_repo
from .memory import remember
from .retrieve import hybrid_context, search_memories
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
    if args.query:
        rows = hybrid_context(db, args.key, args.query, args.depth, args.limit)
    else:
        rows = context_for(db, args.key, args.depth, args.limit)
    if args.json:
        print(json.dumps(rows, indent=2, default=str))
        return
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


def _search(args) -> None:
    db = connect(args.store)
    ensure_schema(db)
    rows = search_memories(db, args.query, args.limit)
    if args.json:
        print(json.dumps(rows, indent=2, default=str))
        return
    if not rows:
        print(f"no memories similar to {args.query!r}")
        return
    print(f"memories similar to {args.query!r}:")
    for row in rows:
        label = str(row["text"]).replace("\n", " ")
        if len(label) > 90:
            label = label[:87] + "..."
        print(f"  {row['score']:.4f}  {label}")


def _mcp(args) -> None:
    from .mcp_server import run

    run()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="loom", description="Connected context for coding agents.")
    parser.add_argument("--store", default=None, help="Relate store path (default: data/loom.rl)")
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
    ctx.add_argument("--query", default=None, help="also rank memories by vector similarity")
    ctx.add_argument("--json", action="store_true", help="print machine-readable JSON")
    ctx.set_defaults(func=_context)

    search = sub.add_parser("search", help="search memories by meaning")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=10)
    search.add_argument("--json", action="store_true", help="print machine-readable JSON")
    search.set_defaults(func=_search)

    mcp_cmd = sub.add_parser("mcp", help="run the MCP server over stdio for coding agents")
    mcp_cmd.set_defaults(func=_mcp)

    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
