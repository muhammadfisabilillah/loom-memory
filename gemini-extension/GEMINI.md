# Loom context graph (extension guidance)

This project may have a Loom context graph: files, symbols, notes, and
agent memories connected into one graph, queryable through the `loom`
MCP server (tools: `context`, `ask`, `remember`, `search`, `forget`,
`history`).

Guidance for this session:

- To answer "how does X relate to Y" or onboarding questions about this
  codebase, prefer the Loom `ask` tool and report its cited graph paths.
  If an answer is not grounded in the graph, say so instead of guessing.
- Before relying on Loom in a fresh project, run
  `uvx --from loom-context-graph loom setup` in the project root (creates
  `.loom/loom.rl`, ingests code and notes), then `loom doctor`.
- Memories saved with `remember` persist across sessions and clients.
  Auto-captured memories start **pending** and are invisible to retrieval
  until a human accepts them (`loom review` or the web UI) — never treat
  pending items as established facts.
- Local mode is offline by default: `uvx` launching the server may
  download the package once; the graph store itself never leaves the
  machine unless the user explicitly syncs.
