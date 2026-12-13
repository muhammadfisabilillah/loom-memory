# Loom - 2 minute demo script

Target: 1:50. Record at 1400x900 with the UI open and a terminal beside it.

## 60-second cut (README GIF)

1. `pip install loom-context-graph && loom setup` in a small example repo (~15s).
2. `loom context src/main.py` — point at the ranked list with reasons (~15s).
3. `loom ui`, click the same file, show the graph highlight (~15s).
4. In the agent, ask it to use the `loom` MCP tool `context` (~15s).

## 0:00-0:15 - The problem

> "Coding agents forget. The context that would make them useful is scattered
> across the repo, the notes, and what the agent learned last session. And most
> agent memory is flat: embed text, search for similar text."

Show: README one-liner.

## 0:15-0:35 - Ingest

Terminal:

```bash
python -m loom ingest . --project loom
```

> "Loom ingests code, notes, and memories into one embedded graph."

Show: the output line (files, symbols, imports, notes, mentions).

## 0:35-1:00 - The graph and the why

Browser:

1. Open http://127.0.0.1:8000
2. Click `loom/db.py`
3. Point at the context panel: importing files at distance 1, notes at 1,
   symbols at 1, then distance 2 neighbours.

> "Every result has a reason: a relationship and a distance, not a similarity
> score. This file matters because it imports the seed; this note mentions it."

## 1:00-1:20 - Semantic memory

In the search box:

```
where is the web server defined
```

Show the "Memories - semantic" section with scores, click the top memory.

> "Vector search over memories, fused with the graph. The memory about FastAPI
> comes back by meaning, and it is already attached to app/main.py in the graph."

## 1:20-1:40 - Agent-native

Terminal:

```bash
python -m loom context loom/db.py --query "where is the web server defined" --json
python -m loom mcp
```

> "The same tools are a CLI with JSON output and an MCP server, so any coding
> agent can call context, remember, and search directly."

## 1:40-1:55 - Close

Show `data/loom.rl` in the file tree and the repo.

> "One portable store file, embedded with Relate, no server to deploy. Clone it,
> run it, and the graph is right there. That is Loom."

## Checklist before recording

- [ ] Server running, graph loaded, no console errors
- [ ] Terminal font large enough to read
- [ ] Demo store has the seeded memories (`python scripts/seed_demo.py`)
- [ ] Record 1-2 takes, keep the best one under 2:00
