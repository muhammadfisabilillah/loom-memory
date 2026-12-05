# Konteks

A local context graph that connects your code, notes, and agent memories, so an AI agent can retrieve the context that actually matters.

> "Konteks" is Indonesian for "context".

## Use case

Coding agents forget. Every session starts cold, and the useful context is scattered across three places: the repository, design notes, and things the agent learned in earlier sessions. Konteks ingests all three into one embedded graph and answers a single question: **given this file or symbol, what context should the agent see next?**

The relationships that matter:

- a file `IMPORTS` another file
- a note `MENTIONS` a file, symbol, or topic
- a memory is `ABOUT` a file, symbol, or topic
- a topic `LINKS_TO` notes, memories, and code

That is the difference between "similar text" and "connected context": a memory about `db.py` is relevant to `ingest.py` because `ingest.py` imports `db.py`, even if the two texts share no words.

![Konteks web UI](docs/ui.png)

## How it uses Relate

- **Mode:** single file (`data/konteks.rl`) by default. A directory store is supported with `--store`.
- **Why this mode:** a single portable file is trivial for a judge to inspect, copy, and ship. Relate's write-ahead log keeps it durable while the app runs, and the same file works from the CLI, Python, and the MCP server.
- **What the graph models:** `Project`, `File`, `Symbol`, `Note`, `Memory`, and `Topic` nodes connected by `CONTAINS`, `IMPORTS`, `DEFINES`, `MENTIONS`, `ABOUT`, and `LINKS_TO` relationships.

Relate is used as the embedded engine behind the whole product: schema (constraints and indexes), parameterized statements, multi-hop Cypher traversals, transactions during ingestion, and vector search for memories (stretch goal).

## Setup and run

Prerequisites: Python 3.11+.

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # macOS / Linux
pip install -r requirements.txt
```

Create the store and load this workspace:

```bash
python -m konteks ingest . --project konteks
```

Ask what context is connected to a file:

```bash
python -m konteks context konteks/db.py
```

Remember something an agent learned, and attach it to code or a topic:

```bash
python -m konteks remember "The store lives at data/konteks.rl" --about konteks/db.py --project konteks
```

Run the checks (idempotency + context retrieval):

```bash
python scripts/check.py
```

Run the web UI:

```bash
uvicorn app.main:app --reload
# open http://127.0.0.1:8000
```

## Where the data lives

`data/konteks.rl` — a single Relate store file, committed to this repository so judges can inspect it without running anything.

## Project layout

```
konteks/            Python package (ingestion, graph queries, CLI)
app/                FastAPI app serving the graph UI
ui/                 Static web UI
scripts/            Smoke test and demo data loaders
docs/               Architecture and graph schema notes
data/               The persistent Relate store
```

## License

MIT
