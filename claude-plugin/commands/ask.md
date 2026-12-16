---
description: Ask the codebase via Loom — answer grounded in cited graph paths
argument-hint: "<question, ideally naming a file or symbol>"
---

Use the Loom `ask` MCP tool to answer this question about the current project:

$ARGUMENTS

Report the grounded evidence with its citations (the graph paths). If the
answer is not grounded, say so plainly instead of guessing. If Loom reports
no store/context yet, run `/loom:setup` first.
