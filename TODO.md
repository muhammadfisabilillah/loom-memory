# TODO

## 6-day roadmap

| Day | Date | Goal | Done |
| --- | --- | --- | --- |
| 1 | Dec 5 | Core graph + context query (vertical slice) | [x] |
| 2 | Dec 6 | Web UI (FastAPI + graph view) | [x] |
| 3 | Dec 7 | Hybrid retrieval (vector search) + MCP tool | [ ] |
| 4 | Dec 8 | Polish: sample data, tests, error handling | [ ] |
| 5 | Dec 9 | Final README, screenshots, demo script | [ ] |
| 6 | Dec 10 | Record demo video, submit on Devpost | [ ] |
| buffer | Dec 11 | Fixes only | [ ] |

Deadline: **Dec 11, 2026 18:00 PST** = **Dec 12, ~09:00 WIB**.

---

## Day 1 - Core graph + context query (DONE)

Objective: one command ingests a workspace, one command answers
"what context matters for this file?", both backed by `data/konteks.rl`.

### Block 1 - Repo ingestion

- [x] `konteks/util.py`: stable node ids (`sha1(label + key)`), path normalization, language detection
- [x] `konteks/ingest_repo.py`: walk the workspace, skipping `.git`, `.venv`, `data`, `__pycache__`
- [x] MERGE `Project` and `File` nodes (`path`, `language`, `size`)
- [x] Python: parse imports with `ast` and resolve them to `File` nodes -> `[:IMPORTS]`
- [x] Python: parse functions/classes -> `Symbol` nodes -> `[:DEFINES]`
- [x] Idempotency: running ingestion twice must not change node counts
- [x] Acceptance: run on this repo; `MATCH (f:File) RETURN count(f)` equals the file count; second run gives the same number

### Block 2 - Notes and memories

- [x] `konteks/ingest_notes.py`: scan `**/*.md`, MERGE `Note` (`title`, `path`, `text`)
- [x] `[[wikilinks]]` -> `[:LINKS_TO]`
- [x] Mentions of known file paths -> `[:MENTIONS]`
- [x] `konteks/memory.py`: `remember(text, about=[...])` -> `Memory` node + `[:ABOUT]`
- [x] Acceptance: a note mentioning `konteks/db.py` creates a `MENTIONS` edge; a memory about `db.py` is queryable

### Block 3 - Context query

- [x] `konteks/context.py`: `context_for(path, depth=3, limit=40)` returns ranked neighbours with distance and reason
- [x] CLI: `python -m konteks ingest`, `python -m konteks remember "..."`, `python -m konteks context <path>`
- [x] Parameterized Cypher only, bounded results with `LIMIT`
- [x] Acceptance: `context konteks/db.py` returns importing files, mentioning notes and memories, ordered by distance

### Block 4 - Wrap up

- [x] `scripts/check.py`: assertions for counts, idempotency and query output
- [x] Update README usage section
- [x] Commit on `dev`, run the check, merge into `main`, push both branches

### Definition of done (Day 1)

- [x] `python -m konteks ingest` builds the graph from one command
- [x] `python -m konteks context <file>` returns connected context
- [x] `data/konteks.rl` is committed and inspectable
- [x] `main` contains a working version

---

## Day 2 - Web UI

- [x] `app/main.py`: FastAPI app with `GET /api/graph`, `GET /api/context?key=...`, `GET /api/search?q=...`, `GET /api/stats`
- [x] `ui/index.html`: graph canvas (force layout) + context side panel
- [x] Click a node -> highlight neighbours and show reasons (distance + relationship path)
- [x] Search box: jump to a file or symbol
- [x] Serve the UI from FastAPI at `/`
- [x] Screenshot for the README (`docs/ui.png`)
- [x] Interactive controls: drag nodes, pan, zoom, hover tooltip, per-kind filters, Fit/Reheat, dimming on selection

Note: Relate connections are thread-affine, so the API endpoints are `async`
and all queries run on the event-loop thread that opened the connection.
