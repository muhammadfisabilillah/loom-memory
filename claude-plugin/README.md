# Loom plugin for Claude Code

Connected context graph for Claude Code: files, symbols, notes, and
memories become one graph that Claude can query across sessions.

## Install

From this repository checkout, add the plugin directory to Claude Code's
plugin system (marketplace listing pending). Requirements: `uv` and
Python 3.11+ — the MCP server is launched with
`uvx --from loom-context-graph loom mcp`, so no prior `pip install` is
required. If you already have the `loom` command installed, you can
replace the command in `.mcp.json` with `"loom"` / `["mcp"]`.

## What you get

- MCP tools: `context`, `ask`, `remember`, `search`, `forget`, `history`
- `/loom:ask <question>` — answer grounded in cited graph paths
- `/loom:setup` — init the project store, ingest, and verify with doctor

Suggested first run in a new project: `/loom:setup`, then
`/loom:ask What is connected to src/main.py?`
