"""MCP server exposing Loom's context tools to coding agents.

Run it over stdio with `python -m loom mcp`. Tools:

- `context`   - graph context for a file/symbol, optionally hybrid with a query
- `remember`  - store a memory and attach it to code, notes, or topics
- `search`    - vector search over memories
- `ask`       - onboarding: answer a codebase question with graph citations
"""

from __future__ import annotations

import json

from mcp.server.mcpserver import MCPServer

from .context import context_for as _context_for
from .db import connect
from .impact import impact_for
from .memory import remember as _remember
from .onboarding import ask as _ask
from .retrieve import _memory_meta, hybrid_context, search_all, search_memories as _search_memories
from .review import forget_memory, list_memories, memory_history

mcp = MCPServer("loom")

_db = None


def db():
    """One connection, created on the thread that serves the tools."""
    global _db
    if _db is None:
        _db = connect()
    return _db


@mcp.prompt()
async def loom_context(key: str, query: str = "") -> str:
    """Auto-inject Loom context for a file/symbol at session start.

    Expands to a user message containing the reranked context (graph
    neighbours + trusted memories) so a fresh agent session starts warm
    without anyone calling tools manually.
    """
    # Prompts may render on a different thread than tools; Relate
    # connections are thread-affine, so use a dedicated one here.
    conn = connect()
    try:
        rows = hybrid_context(conn, key, query, limit=20) if query else _context_for(conn, key, limit=20)
    finally:
        conn.close()
    lines = [f"Loom context for {key!r} (trusted memories only; call loom review for pending):"]
    for row in rows:
        if row["kind"] == "Memory" and (row.get("confidence") or 1.0) < 0.3:
            continue  # never auto-inject low-confidence memories
        via = " > ".join(row.get("via") or []) or "-"
        label = str(row.get("label") or row.get("text") or row.get("key", "")).replace("\n", " ")
        lines.append(f"- [{row['kind']}] {label} (distance {row.get('distance')}, via {via})")
    return "\n".join(lines)


@mcp.resource("loom://project/summary", mime_type="application/json")
async def project_summary() -> str:
    """Graph counts and the most recent trusted memories (session-start briefing)."""
    counts = {
        row["label"]: row["n"]
        for row in db().execute("MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n")
    }
    recent = memory_history(db(), limit=10)
    recent = [r for r in recent if r["review_status"] == "approved"][:10]
    return json.dumps({"counts": counts, "recent_memories": recent}, indent=2, default=str)


@mcp.resource("loom://pending-review", mime_type="application/json")
async def pending_review() -> str:
    """Auto-captured memories awaiting human review (not yet trusted)."""
    return json.dumps(list_memories(db(), "pending"), indent=2, default=str)


@mcp.resource("loom://memory/{memory_id}", mime_type="application/json")
async def memory_resource(memory_id: str) -> str:
    """One memory by id, including its review status and history neighbours."""
    rows = [r for r in memory_history(db(), limit=500) if r["id"] == memory_id]
    return json.dumps(rows[0] if rows else {"error": f"no memory {memory_id!r}"}, indent=2, default=str)


@mcp.tool()
async def forget(memory_id: str, reason: str = "") -> str:
    """Forget a memory (append-only: node kept for history, retrieval stops seeing it)."""
    try:
        result = forget_memory(db(), memory_id, reason)
    except LookupError:
        return json.dumps({"error": f"no memory {memory_id!r}"})
    return json.dumps(result, default=str)


@mcp.tool()
async def history(key: str = "", limit: int = 20) -> str:
    """Memory history for a file/symbol/topic (all review statuses, newest first)."""
    return json.dumps(memory_history(db(), key or None, limit), indent=2, default=str)


@mcp.tool()
async def context(key: str, query: str = "", depth: int = 3, limit: int = 40, impact: bool = False, include_pending: bool = False) -> str:
    """Return the graph context connected to a file, symbol, note, or memory.

    Pass a query to also rank memories by vector similarity (hybrid retrieval).
    With `impact=True`, instead list files that transitively depend on `key`
    (reverse IMPORTS/CALLS), with the depth each was reached at.
    """
    if impact:
        return json.dumps(impact_for(db(), key), indent=2, default=str)
    if query:
        rows = hybrid_context(db(), key, query, depth, limit, include_pending=include_pending)
    else:
        rows = _context_for(db(), key, depth, limit)
        if not include_pending:
            meta = _memory_meta(db())
            rows = [
                r for r in rows
                if r["kind"] != "Memory"
                or meta.get(r["key"], {}).get("review_status", "approved") == "approved"
            ]
    return json.dumps(rows, indent=2, default=str)


@mcp.tool()
async def ask(question: str, limit: int = 10, depth: int = 3) -> str:
    """Onboarding: answer a free-text codebase question with cited evidence.

    Every evidence item carries citations — the graph path it was reached
    by (for graph-grounded hits) or a VECTOR marker (semantic-only hits).
    `grounded` is true when at least one item is graph-cited. No LLM is
    involved; this returns evidence for the caller to reason over.
    """
    return json.dumps(_ask(db(), question, limit=limit, depth=depth), indent=2, default=str)


@mcp.tool()
async def remember(
    text: str, about: list[str] | None = None, project: str = "loom",
    confidence: float = 1.0, force: bool = False,
) -> str:
    """Store a memory and attach it to files, symbols, notes, or topics.

    Duplicates (exact or near-identical) return the existing memory id with
    `deduped: true` unless `force` is set. `confidence` is 0..1.
    """
    result = _remember(db(), text, about or [], "mcp", project or None,
                       confidence=confidence, dedupe=not force)
    return json.dumps(result, default=str)


@mcp.tool()
async def search(query: str, limit: int = 10, documents: bool = False, include_pending: bool = False) -> str:
    """Search by meaning with the vector indexes.

    Default searches trusted memories only; `documents=True` also searches
    symbols and notes and returns one merged ranking. Pending
    (auto-captured, unreviewed) memories need `include_pending=True`.
    """
    if documents:
        rows = search_all(db(), query, limit, include_pending=include_pending)
    else:
        rows = _search_memories(db(), query, limit, include_pending=include_pending)
    return json.dumps(rows, indent=2, default=str)


def run() -> None:
    mcp.run()


if __name__ == "__main__":
    run()
