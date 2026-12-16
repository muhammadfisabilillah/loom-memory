# Loom extension for Gemini CLI

Connected context graph for Gemini CLI: files, symbols, notes, and
memories become one graph Gemini can query across sessions.

## Install

```
gemini extensions install https://github.com/muhammadfisabilillah/loom-memory
```

(from a local checkout: `gemini extensions install ./gemini-extension`)

Requirements: `uv` and Python 3.11+ — the MCP server launches via
`uvx --from loom-context-graph loom mcp`, so no prior `pip install` is
required. If you already have the `loom` command, you can instead set
`"command": "loom"`, `"args": ["mcp"]` in `gemini-extension.json`.

## What you get

- MCP tools: `context`, `ask`, `remember`, `search`, `forget`, `history`
- Project guidance from `GEMINI.md` (prefer grounded `ask` answers with
  citations; pending captured memories are not trusted facts)

Suggested first run in a new project: `loom setup` (via the uvx command
above), then ask Gemini: "What is connected to src/main.py?"
