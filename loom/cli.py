"""Command line interface for Loom."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .audit import decision_timeline
from .context import context_for
from .db import connect, connect_path
from .onboarding import ask as ask_question
from .doctor import has_failures, run_checks
from .capture import capture_commits, capture_text
from .hooks import install_hooks
from .impact import impact_for
from .report import graph_report
from .status import get_status
from .sync import pull_store, push_store, resolve_token
from .watch import run_watch
from .ingest_notes import ingest_notes
from .ingest_repo import ingest_repo
from .memory import remember
from .reembed import reembed
from .review import forget_memory, list_memories, memory_history, set_review_status
from .retrieve import hybrid_context, search_all, search_memories
from .schema import ensure_schema
from .store import STORE_ENV, init_store
from .termstyle import Styler


def _ingest(args) -> None:
    db = connect(args.store)
    ensure_schema(db)
    repo = ingest_repo(db, args.root, args.project)
    notes = ingest_notes(db, args.root, args.project)
    print(f"store {connect_path(args.store)}")
    print(
        f"ingested {repo['files']} files, {repo['symbols']} symbols, "
        f"{repo['imports']} imports, {notes['notes']} notes, {notes['mentions']} mentions"
    )
    if repo.get("pruned") or repo.get("renamed") or notes.get("pruned"):
        print(
            f"pruned {repo.get('pruned', 0)} deleted files, "
            f"{notes.get('pruned', 0)} deleted notes; migrated {repo.get('renamed', 0)} renames"
        )


def _init(args) -> None:
    target = init_store(args.directory)
    print(f"store {target}")
    print("next: loom ingest . --project " + Path(args.directory).resolve().name)


def _ui(args) -> None:
    import os
    import threading
    import webbrowser

    store = connect_path(args.store)
    os.environ[STORE_ENV] = str(store)

    import uvicorn

    url = f"http://127.0.0.1:{args.port}"
    print(f"store {store}")
    print(f"serving the UI at {url}")
    if not args.no_open:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    uvicorn.run("app.main:app", host=args.host, port=args.port, log_level="info")


def _remember(args) -> None:
    db = connect(args.store)
    ensure_schema(db)
    result = remember(db, args.text, args.about, args.source, args.project,
                      confidence=args.confidence, dedupe=not args.force)
    suffix = " (duplicate, not stored)" if result.get("deduped") else ""
    print(f"remembered {result['id']} ({result['node']} nodes, {result['topic']} topics){suffix}")


def _context(args) -> None:
    sty = Styler.from_args(args)
    db = connect(args.store)
    if getattr(args, "impact", False):
        result = impact_for(db, args.key)
        if args.json:
            print(json.dumps(result, indent=2, default=str))
            return
        if not result["found"]:
            print(f"no file found for {args.key!r}")
            return
        print(sty.header(f"impact of {result['seed']}: {len(result['affected'])} dependent file(s)"))
        for row in result["affected"]:
            print(f"  depth {row['depth']}  {row['path']}  (via {row['via']})")
        return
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
    print(sty.header(f"context for {args.key}:"))
    for row in rows:
        label = str(row["label"]).replace("\n", " ")
        if len(label) > 90:
            label = label[:87] + "..."
        via = " > ".join(row["via"]) if row.get("via") else ""
        print(f"  {sty.score(row.get('score') or 0)}  {sty.kind(str(row['kind']))} {label}  {sty.dim(f'[{via}]')}")


def _search(args) -> None:
    sty = Styler.from_args(args)
    db = connect(args.store)
    ensure_schema(db)
    if args.all:
        rows = search_all(db, args.query, args.limit)
        if args.json:
            print(json.dumps(rows, indent=2, default=str))
            return
        if not rows:
            print(f"nothing similar to {args.query!r}")
            return
        print(sty.header(f"memories, symbols and notes similar to {args.query!r}:"))
        for row in rows:
            label = str(row.get("label") or row.get("text") or "").replace("\n", " ")
            if len(label) > 90:
                label = label[:87] + "..."
            print(f"  {sty.score(row['score'], 4)}  {sty.kind(str(row['kind']))} {label}")
        return
    rows = search_memories(db, args.query, args.limit)
    if args.json:
        print(json.dumps(rows, indent=2, default=str))
        return
    if not rows:
        print(f"no memories similar to {args.query!r}")
        return
    print(sty.header(f"memories similar to {args.query!r}:"))
    for row in rows:
        label = str(row["text"]).replace("\n", " ")
        if len(label) > 90:
            label = label[:87] + "..."
        print(f"  {sty.score(row['score'], 4)}  {label}")


def _capture(args) -> None:
    db = connect(args.store)
    try:
        ensure_schema(db)
        project = args.project or Path(args.root).resolve().name
        if args.commits:
            result = capture_commits(db, args.root, count=args.commits, project=project)
        else:
            text = Path(args.transcript).read_text(encoding="utf-8-sig") if args.transcript != "-" else sys.stdin.read()
            result = capture_text(db, text, source="transcript", project=project)
    finally:
        db.close()
    print(
        f"extracted {result['extracted']}, stored {len(result['stored'])} pending, "
        f"{result['duplicates']} duplicates skipped — review with: loom review"
    )


def _review(args) -> None:
    db = connect(args.store)
    try:
        ensure_schema(db)
        if args.accept or args.reject:
            action = "approved" if args.accept else "rejected"
            targets = args.accept or args.reject
            if targets == ["all"]:
                ids = [r["id"] for r in list_memories(db, "pending", limit=200)]
            else:
                ids = targets
            done = 0
            for memory_id in ids:
                try:
                    set_review_status(db, memory_id, action)
                    done += 1
                except LookupError:
                    print(f"no memory {memory_id!r}")
            print(f"{action}: {done} memor{'y' if done == 1 else 'ies'}")
            return
        rows = list_memories(db, "pending")
        if args.json:
            print(json.dumps(rows, indent=2, default=str))
            return
        if not rows:
            print("no pending memories")
            return
        print(f"pending memories ({len(rows)}):")
        for row in rows:
            about = ", ".join(row["about"]) or "-"
            print(f"  {row['id']}  [{row['kind'] or '?'}] {row['text'][:100]}  (about: {about})")
    finally:
        db.close()


def _forget(args) -> None:
    db = connect(args.store)
    try:
        ensure_schema(db)
        result = forget_memory(db, args.memory_id, args.reason)
        print(f"forgotten {result['id']} (kept in history, excluded from retrieval)")
    except LookupError:
        print(f"no memory {args.memory_id!r}")
        raise SystemExit(1)
    finally:
        db.close()


def _history(args) -> None:
    db = connect(args.store)
    try:
        rows = memory_history(db, args.key or None, args.limit)
    finally:
        db.close()
    if args.json:
        print(json.dumps(rows, indent=2, default=str))
        return
    if not rows:
        print("no memories found")
        return
    sty = Styler.from_args(args)
    paint = {"approved": sty.good, "pending": sty.warn, "rejected": sty.bad, "forgotten": sty.dim}
    for row in rows:
        status = paint.get(row["review_status"], sty.bold)(f"[{row['review_status']}]")
        print(f"{sty.dim(str(row['created_at']))}  {status} {row['text'][:110]}")


def _resolve_question(question: str | None, styler: Styler | None = None) -> str:
    """Bare `loom ask` should prompt, not dump argparse usage.

    Explicit question wins; otherwise read one line from stdin (interactive
    prompt on a TTY, piped line in scripts). Empty input is a friendly
    usage error, exit 2 like argparse.
    """
    if question:
        return question
    prompt = styler.header("question:") + " " if styler is not None else "question: "
    try:
        entered = (input(prompt) if sys.stdin.isatty() else sys.stdin.readline()).strip()
    except EOFError:  # prompt stdin already at EOF (e.g. /dev/null under a pty)
        entered = ""
    if entered:
        return entered
    print('error: a question is required, e.g.: loom ask "What is connected to loom/db.py?"',
          file=sys.stderr)
    raise SystemExit(2)


def _ask(args) -> None:
    sty = Styler.from_args(args)
    question = _resolve_question(getattr(args, "question", None), sty)
    db = connect(args.store)
    try:
        ensure_schema(db)
        result = ask_question(db, question, limit=args.limit, depth=args.depth)
    finally:
        db.close()
    if args.json:
        print(json.dumps(result, indent=2, default=str))
        return
    print(f"{sty.header('question:')} {result['question']}")
    if result["anchors"]:
        print(f"{sty.good('grounded in graph via:')} {', '.join(result['anchors'])}")
    else:
        print(sty.warn("no graph anchor in the question — semantic matches only (weaker citations)"))
    if not result["evidence"]:
        print(sty.dim("no evidence found in the graph for this question"))
        return
    for i, item in enumerate(result["evidence"], start=1):
        label = str(item.get("label") or item["key"]).replace("\n", " ")
        if len(label) > 90:
            label = label[:87] + "..."
        print(f"{sty.dim(f'{i}.')} {sty.kind(str(item['kind']))} {label}")
        for citation in item["citations"]:
            print(f"   {sty.dim('cited:')} {sty.dim(citation)}")


def _audit(args) -> None:
    db = connect(args.store)
    try:
        rows = decision_timeline(db, args.key or None, args.kind or None, args.limit)
    finally:
        db.close()
    if args.json:
        print(json.dumps(rows, indent=2, default=str))
        return
    if not rows:
        print("no decision events found")
        return
    sty = Styler.from_args(args)
    paint = {"created": sty.good, "reviewed": sty.warn, "contradiction": sty.bad}
    for row in rows:
        text = str(row.get("text") or "").replace("\n", " ")
        if len(text) > 100:
            text = text[:97] + "..."
        kind = sty.dim(f"[{row['kind']}] ") if row.get("kind") else ""
        event = paint.get(row["event"], sty.bold)(f"{row['event']:<12}")
        print(f"{sty.dim(str(row.get('at')))}  {event} {kind}{text}")


def _report(args) -> None:
    db = connect(args.store)
    try:
        report = graph_report(db)
    finally:
        db.close()
    if args.json:
        print(json.dumps(report, indent=2, default=str))
        return
    print(f"circular imports: {report['cycle_count']}")
    for cycle in report["cycles"]:
        print("  " + " -> ".join(cycle))
    print(f"orphan files: {report['orphan_count']}")
    for path in report["orphans"]:
        print(f"  {path}")


def _reembed(args) -> None:
    db = connect(args.store)
    try:
        ensure_schema(db)
        counts = reembed(db, force=args.force)
    finally:
        db.close()
    print(
        f"re-embedded ({counts['embedder']}): "
        + ", ".join(f"{label}={counts[label]}" for label in ("Memory", "Symbol", "Note"))
    )


def _watch(args) -> None:
    db = connect(args.store)
    try:
        ensure_schema(db)
        project = args.project or Path(args.root).resolve().name
        ingest_repo(db, args.root, project)
        ingest_notes(db, args.root, project)
        run_watch(db, args.root, project, interval=args.interval, debounce=args.debounce)
    finally:
        db.close()


def _status(args) -> None:
    db = connect(args.store)
    try:
        ensure_schema(db)
        status = get_status(db, args.root, args.project)
    finally:
        db.close()
    if args.json:
        print(json.dumps(status, indent=2))
        return
    print(f"store: {connect_path(args.store)}")
    counts = ", ".join(f"{label}={n}" for label, n in sorted(status["counts"].items()))
    print(f"graph: {counts or '(empty)'}")
    print(f"last ingest: {status['last_ingest_at'] or 'never'}")
    if status["pending_total"]:
        print(f"pending changes ({status['pending_total']}; run `loom ingest .` or `loom watch`):")
        for kind in ("new", "modified", "deleted"):
            for rel in status["pending"][kind][:20]:
                print(f"  {kind:<8} {rel}")
    else:
        print("pending changes: none — graph is fresh")


def _install_hooks(args) -> None:
    for line in install_hooks(args.root, args.project):
        print(line)
    print("post-commit and post-checkout will now re-ingest this project (failures never block git)")


def _push(args) -> None:
    result = push_store(connect_path(args.store), args.url, resolve_token(args.token), args.project)
    print(f"pushed to hosted project {result.get('project')} ({result.get('bytes')} bytes)")


def _pull(args) -> None:
    result = pull_store(args.url, resolve_token(args.token), args.project, connect_path(args.store))
    print(f"pulled hosted project {result['project']} -> {result['store']} ({result['bytes']} bytes, previous kept as .bak)")


def _doctor(args) -> None:
    sty = Styler.from_args(args)
    checks = run_checks(args.store, args.project)
    if args.json:
        print(json.dumps([check.as_dict() for check in checks], indent=2))
    else:
        paint = {"ok": sty.good, "warn": sty.warn, "fail": sty.bad}
        for check in checks:
            status = paint.get(check.status, sty.bold)(f"[{check.status:<4}]")
            print(f"{status} {sty.bold(check.name)}: {check.detail}")
            if check.fix:
                print(f"       {sty.warn('fix:')} {sty.dim(check.fix)}")
        failed = sum(1 for check in checks if check.status == "fail")
        warned = sum(1 for check in checks if check.status == "warn")
        failed_text = sty.bad(f"{failed} failed") if failed else f"{failed} failed"
        print(f"\n{len(checks)} checks, {failed_text}, {warned} warnings")
    if has_failures(checks):
        raise SystemExit(1)


def _mcp(args) -> None:
    from .mcp_server import run

    run()


def _install_mcp(args) -> None:
    from .mcp_install import install_all

    project = Path(args.project).resolve() if args.project else Path.cwd()
    store = connect_path(args.store) if args.store else None
    for line in install_all(project=project, dry_run=args.dry_run, store=store):
        print(line)
    print("restart your agent client so it discovers the loom tools")


def _setup(args) -> None:
    from .mcp_install import install_all

    project = Path(args.directory).resolve()
    project.mkdir(parents=True, exist_ok=True)

    store = init_store(project)
    print(f"store {store}")

    db = connect(store)
    try:
        ensure_schema(db)
        repo = ingest_repo(db, project, args.project or project.name)
        notes = ingest_notes(db, project, args.project or project.name)
        print(
            f"ingested {repo['files']} files, {repo['symbols']} symbols, "
            f"{repo['imports']} imports, {notes['notes']} notes, "
            f"{notes['mentions']} mentions"
        )
    finally:
        db.close()

    for line in install_all(project=project, dry_run=args.dry_run, store=store):
        print(line)

    print("")
    print("done. next steps:")
    print(f"  1. open the graph UI from the project folder:  loom ui")
    print("     then visit http://127.0.0.1:8000")
    print("  2. restart your agent client so it discovers the loom tools")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="loom", description="Connected context for coding agents.")
    parser.add_argument("--store", default=None, help="Relate store path (default: data/loom.rl)")
    parser.add_argument("--version", action="version", version=f"loom {__version__}")
    parser.add_argument("--no-color", action="store_true", help="disable ANSI colors in terminal output")
    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", help="check Python, dependencies, store, and MCP registration")
    doctor.add_argument("--project", default=None, help="project directory (default: current)")
    doctor.add_argument("--json", action="store_true", help="print machine-readable JSON")
    doctor.set_defaults(func=_doctor)

    init = sub.add_parser("init", help="create a .loom/loom.rl store in a project folder")
    init.add_argument("directory", nargs="?", default=".", help="project folder (default: current)")
    init.set_defaults(func=_init)

    ui = sub.add_parser("ui", help="serve the graph UI for the active store")
    ui.add_argument("--host", default="127.0.0.1")
    ui.add_argument("--port", type=int, default=8000)
    ui.add_argument("--no-open", action="store_true", help="do not open a browser")
    ui.set_defaults(func=_ui)

    ingest = sub.add_parser("ingest", help="ingest code and notes")
    ingest.add_argument("root", nargs="?", default=".")
    ingest.add_argument("--project", default=None)
    ingest.set_defaults(func=_ingest)

    mem = sub.add_parser("remember", help="store a memory")
    mem.add_argument("text")
    mem.add_argument("--about", action="append", default=[])
    mem.add_argument("--source", default="cli")
    mem.add_argument("--project", default=None)
    mem.add_argument("--confidence", type=float, default=1.0, help="0..1 confidence in this memory")
    mem.add_argument("--force", action="store_true", help="store even if a duplicate exists")
    mem.set_defaults(func=_remember)

    ctx = sub.add_parser("context", help="show context connected to a file or symbol")
    ctx.add_argument("key")
    ctx.add_argument("--depth", type=int, default=3)
    ctx.add_argument("--limit", type=int, default=40)
    ctx.add_argument("--query", default=None, help="also rank memories by vector similarity")
    ctx.add_argument("--impact", action="store_true", help="list files that transitively depend on this file")
    ctx.add_argument("--json", action="store_true", help="print machine-readable JSON")
    ctx.set_defaults(func=_context)

    search = sub.add_parser("search", help="search memories by meaning")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=10)
    search.add_argument("--json", action="store_true", help="print machine-readable JSON")
    search.add_argument("--all", action="store_true", help="search memories, symbols and notes")
    search.set_defaults(func=_search)

    reembed_cmd = sub.add_parser("reembed", help="(re)compute embeddings with the active embedder")
    reembed_cmd.add_argument("--force", action="store_true", help="recompute all embeddings")
    reembed_cmd.set_defaults(func=_reembed)

    report_cmd = sub.add_parser("report", help="circular imports and orphan files")
    report_cmd.add_argument("--json", action="store_true", help="print machine-readable JSON")
    report_cmd.set_defaults(func=_report)

    capture = sub.add_parser("capture", help="extract pending memories from a transcript or git history")
    capture.add_argument("transcript", nargs="?", default=None, help="transcript file ('-' = stdin)")
    capture.add_argument("--commits", type=int, default=0, help="also capture from the last N commits")
    capture.add_argument("--root", default=".")
    capture.add_argument("--project", default=None)
    capture.set_defaults(func=_capture)

    review = sub.add_parser("review", help="list/accept/reject pending auto-captured memories")
    review.add_argument("--accept", nargs="+", default=None, metavar="ID", help="accept ids (or 'all')")
    review.add_argument("--reject", nargs="+", default=None, metavar="ID", help="reject ids (or 'all')")
    review.add_argument("--json", action="store_true", help="print machine-readable JSON")
    review.set_defaults(func=_review)

    forget_cmd = sub.add_parser("forget", help="forget a memory (append-only, kept in history)")
    forget_cmd.add_argument("memory_id")
    forget_cmd.add_argument("--reason", default="")
    forget_cmd.set_defaults(func=_forget)

    history_cmd = sub.add_parser("history", help="memory history for a target (all statuses)")
    history_cmd.add_argument("key", nargs="?", default="")
    history_cmd.add_argument("--limit", type=int, default=20)
    history_cmd.add_argument("--json", action="store_true", help="print machine-readable JSON")
    history_cmd.set_defaults(func=_history)

    ask_cmd = sub.add_parser("ask", help="ask the codebase (onboarding): cited graph evidence, no LLM")
    ask_cmd.add_argument("question", nargs="?", default=None,
                         help="free-text question naming a file/symbol if you can (omit to be prompted)")
    ask_cmd.add_argument("--limit", type=int, default=10)
    ask_cmd.add_argument("--depth", type=int, default=3)
    ask_cmd.add_argument("--json", action="store_true", help="print machine-readable JSON")
    ask_cmd.set_defaults(func=_ask)

    audit_cmd = sub.add_parser("audit", help="decision timeline per file/symbol (oldest first)")
    audit_cmd.add_argument("key", nargs="?", default="", help="filter: memories about this file/symbol/topic")
    audit_cmd.add_argument("--kind", default=None, help="filter by memory kind (decision/constraint/fact)")
    audit_cmd.add_argument("--limit", type=int, default=200)
    audit_cmd.add_argument("--json", action="store_true", help="print machine-readable JSON")
    audit_cmd.set_defaults(func=_audit)

    push = sub.add_parser("push", help="push the local store to a hosted Loom project")
    push.add_argument("--url", default="http://127.0.0.1:8000")
    push.add_argument("--token", default=None, help="Bearer token (or env LOOM_TOKEN)")
    push.add_argument("--project", required=True, help="hosted project id")
    push.set_defaults(func=_push)

    pull = sub.add_parser("pull", help="pull a hosted project's store down (backs up current)")
    pull.add_argument("--url", default="http://127.0.0.1:8000")
    pull.add_argument("--token", default=None, help="Bearer token (or env LOOM_TOKEN)")
    pull.add_argument("--project", required=True, help="hosted project id")
    pull.set_defaults(func=_pull)

    watch = sub.add_parser("watch", help="watch files and re-ingest on change")
    watch.add_argument("root", nargs="?", default=".")
    watch.add_argument("--project", default=None)
    watch.add_argument("--interval", type=float, default=1.0, help="poll interval seconds")
    watch.add_argument("--debounce", type=float, default=1.5, help="quiet window before ingest")
    watch.set_defaults(func=_watch)

    status = sub.add_parser("status", help="graph counts, last ingest, and pending changes")
    status.add_argument("root", nargs="?", default=".")
    status.add_argument("--project", default=None)
    status.add_argument("--json", action="store_true", help="print machine-readable JSON")
    status.set_defaults(func=_status)

    hooks = sub.add_parser("install-hooks", help="install git hooks that re-ingest after commit/checkout")
    hooks.add_argument("root", nargs="?", default=".")
    hooks.add_argument("--project", default=None)
    hooks.set_defaults(func=_install_hooks)

    mcp_cmd = sub.add_parser("mcp", help="run the MCP server over stdio for coding agents")
    mcp_cmd.set_defaults(func=_mcp)

    install_mcp = sub.add_parser(
        "install-mcp", help="register loom as an MCP server in coding-agent clients"
    )
    install_mcp.add_argument(
        "--project", default=None, help="also write a project opencode.json (default: current dir)"
    )
    install_mcp.add_argument("--store", default=None, help="pin LOOM_STORE to this store path")
    install_mcp.add_argument("--dry-run", action="store_true", help="report writes without saving")
    install_mcp.set_defaults(func=_install_mcp)

    setup = sub.add_parser(
        "setup",
        help="init a store, ingest this folder, register MCP, and show the UI URL",
    )
    setup.add_argument("directory", nargs="?", default=".", help="project folder (default: current)")
    setup.add_argument("--project", default=None, help="project name (default: folder name)")
    setup.add_argument("--dry-run", action="store_true", help="report MCP writes without saving")
    setup.set_defaults(func=_setup)

    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
