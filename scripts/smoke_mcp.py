"""Smoke test the Loom MCP server: list tools and call `search` over stdio.

Spawns `loom mcp`, performs the initialize handshake, lists tools, and calls
`search` with a query. Exits non-zero if anything is missing.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent.parent


async def run() -> int:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "loom", "mcp"],
        cwd=str(ROOT),
    )
    failures: list[str] = []
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = {tool.name for tool in (await session.list_tools()).tools}
            for expected in ("context", "remember", "search"):
                if expected not in tools:
                    failures.append(f"missing tool {expected}")
            print(f"PASS: tools = {sorted(tools)}")

            if "search" in tools:
                result = await session.call_tool("search", {"query": "vector retrieval", "limit": 3})
                text = "".join(
                    block.text for block in result.content if getattr(block, "type", "") == "text"
                )
                hits = json.loads(text or "[]")
                if not hits:
                    failures.append("search over MCP returned nothing")
                else:
                    print(f"PASS: search top hit {hits[0]['score']:.4f}")

    for failure in failures:
        print(f"FAIL: {failure}")
    return 1 if failures else 0


def main() -> int:
    return asyncio.run(run())


if __name__ == "__main__":
    raise SystemExit(main())
