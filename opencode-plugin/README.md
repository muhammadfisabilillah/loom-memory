# Loom plugin for OpenCode

Native OpenCode plugin (server part, OpenCode V2 plugin API) that wires
the Loom context graph into your sessions without hand-editing MCP
config:

- **MCP server registration** — registers `loom mcp` (tools: `context`,
  `ask`, `remember`, `search`, `forget`, `history`) unless a `loom`
  server is already configured. Best-effort: registration failure never
  breaks the plugin.
- **`/loom-ask <question>`** — runs `loom ask --json` and answers from
  the cited graph evidence only.
- **`/loom-setup`** — runs `loom setup` and summarizes the result.
- **Auto-context (default on)** — on the first model call of each
  session, injects a one-line graph summary (file/symbol/memory counts,
  last ingest, pending changes) into the system context. Silent when no
  store exists yet.
- **Capture on idle (opt-in)** — with `captureOnIdle: true`, feeds the
  session transcript tail to `loom capture -` whenever the session goes
  idle; extracted candidates stay **pending** until reviewed.

By default Loom runs via `uvx --from loom-context-graph loom`, so no
prior `pip install` is needed (requires `uv` + Python 3.11+). Override
with plugin options:

```jsonc
{
  "plugins": [
    {
      "package": "./opencode-plugin",
      "options": {
        // "loomCommand": "loom",            // use an installed loom binary
        // "loomCommand": "python",
        // "loomArgsPrefix": ["-m", "loom"],
        // "autoContext": false,
        // "captureOnIdle": true
      }
    }
  ]
}
```

## Install (local directory, not yet on npm)

```
cd opencode-plugin && npm install
```

Then reference it from your project's `opencode.json(c)` as shown above
(path adjusted to where you put it), or drop it under
`.opencode/plugins/loom/` in a project. Publishing to npm
(`opencode-loom-plugin`) is the remaining step once the name is claimed.

Typecheck: `npx tsc -p .` (noEmit).
