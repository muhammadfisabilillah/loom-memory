"""MCP server exposing Loom's context tools to coding agents.

Run it over stdio with `python -m loom mcp`. Tools:

- `context`   - graph context for a file/symbol, optionally hybrid with a query
- `remember`  - store a memory and attach it to code, notes, or topics
- `search`    - vector search over memories
"""

from __future__ import annotations

import json

from mcp.server.mcpserver import MCPServer

from .context import context_for as _context_for
from .db import connect
from .impact import impact_for
from .memory import remember as _remember
from .retrieve import hybrid_context, search_all, search_memories as _search_memories

mcp = MCPServer("loom")

_db = None


def db():
    """One connection, created on the thread that serves the tools."""
    global _db
    if _db is None:
        _db = connect()
    return _db


@mcp.tool()
async def context(key: str, query: str = "", depth: int = 3, limit: int = 40, impact: bool = False) -> str:
    """Return the graph context connected to a file, symbol, note, or memory.

    Pass a query to also rank memories by vector similarity (hybrid retrieval).
    With `impact=True`, instead list files that transitively depend on `key`
    (reverse IMPORTS/CALLS), with the depth each was reached at.
    """
    if impact:
        return json.dumps(impact_for(db(), key), indent=2, default=str)
    if query:
        rows = hybrid_context(db(), key, query, depth, limit)
    else:
        rows = _context_for(db(), key, depth, limit)
    return json.dumps(rows, indent=2, default=str)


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
async def search(query: str, limit: int = 10, documents: bool = False) -> str:
    """Search by meaning with the vector indexes.

    Default searches memories only; `documents=True` also searches symbols
    and notes and returns one merged ranking.
    """
    rows = search_all(db(), query, limit) if documents else _search_memories(db(), query, limit)
    return json.dumps(rows, indent=2, default=str)


def run() -> None:
    mcp.run()


if __name__ == "__main__":
    run()
