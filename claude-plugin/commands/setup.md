---
description: Set up Loom for this project (store, ingest, MCP registration check)
---

Set up Loom in the current project:

1. Run `uvx --from loom-context-graph loom setup` (or `loom setup` if the
   `loom` command is already installed) in the project root.
2. Run `loom doctor` and report any failing check with its printed fix.
3. Summarize the ingest counts (files, symbols, notes) it prints.
