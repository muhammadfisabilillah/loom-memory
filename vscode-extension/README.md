# Loom Context for VS Code

Show the connected context graph for the active file inside VS Code:
which files import it, which symbols it calls, which notes mention it,
and which memories your coding agents saved about it — with the graph
path (`via`) behind every result.

## Requirements

The `loom` command (Python package `loom-context-graph`, Python 3.11+):

```
pip install loom-context-graph
```

Point the extension at a specific executable with the `loom.path`
setting if it is not on your PATH.

## Commands

- **Loom: Set Up Project (setup)** — create `.loom/loom.rl`, ingest this
  folder, and show next steps. Run once per project.
- **Loom: Show Context for Active File** — graph neighbours of the
  current file or symbol, ranked by distance, with reasons.
- **Loom: Ask the Codebase** — free-text question answered from the graph
  with cited paths (no LLM guesswork).
- **Loom: Decision Audit for Active File** — chronological timeline of
  memories/decisions recorded for this file.
- **Loom: Capture Memories from Recent Commits** — extract candidate
  memories from recent commit messages (they stay *pending* until you
  review them).
- **Loom: Review Pending Captured Memories** — accept/reject what agents
  auto-captured.

## How it works

The extension shells out to the `loom` CLI (`loom context/ask/audit
--json`, `loom capture`, `loom review`, `loom setup`) against the
project-local store `.loom/loom.rl`. Local-first: nothing leaves your
machine unless you sync a hosted project yourself.

See the main project: https://github.com/muhammadfisabilillah/loom-memory
