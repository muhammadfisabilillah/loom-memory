# TODO

## 6-day roadmap

| Day | Date | Goal | Done |
| --- | --- | --- | --- |
| 1 | Dec 5 | Core graph + context query (vertical slice) | [x] |
| 2 | Dec 6 | Web UI (FastAPI + graph view) | [x] |
| 3 | Dec 7 | Hybrid retrieval (vector search) + MCP tool | [x] |
| 4 | Dec 8 | Polish: sample data, tests, error handling | [x] |
| 5 | Dec 9 | Final README, screenshots, demo script | [x] |
| 6 | Dec 10 | Record demo video, submit on Devpost | [ ] |
| buffer | Dec 11 | Fixes only | [ ] |

Deadline: **Dec 11, 2026 18:00 PST** = **Dec 12, ~09:00 WIB**.

---

## Day 1 - Core graph + context query (DONE)

Objective: one command ingests a workspace, one command answers
"what context matters for this file?", both backed by `data/loom.rl`.

### Block 1 - Repo ingestion

- [x] `loom/util.py`: stable node ids (`sha1(label + key)`), path normalization, language detection
- [x] `loom/ingest_repo.py`: walk the workspace, skipping `.git`, `.venv`, `data`, `__pycache__`
- [x] MERGE `Project` and `File` nodes (`path`, `language`, `size`)
- [x] Python: parse imports with `ast` and resolve them to `File` nodes -> `[:IMPORTS]`
- [x] Python: parse functions/classes -> `Symbol` nodes -> `[:DEFINES]`
- [x] Idempotency: running ingestion twice must not change node counts
- [x] Acceptance: run on this repo; `MATCH (f:File) RETURN count(f)` equals the file count; second run gives the same number

### Block 2 - Notes and memories

- [x] `loom/ingest_notes.py`: scan `**/*.md`, MERGE `Note` (`title`, `path`, `text`)
- [x] `[[wikilinks]]` -> `[:LINKS_TO]`
- [x] Mentions of known file paths -> `[:MENTIONS]`
- [x] `loom/memory.py`: `remember(text, about=[...])` -> `Memory` node + `[:ABOUT]`
- [x] Acceptance: a note mentioning `loom/db.py` creates a `MENTIONS` edge; a memory about `db.py` is queryable

### Block 3 - Context query

- [x] `loom/context.py`: `context_for(path, depth=3, limit=40)` returns ranked neighbours with distance and reason
- [x] CLI: `python -m loom ingest`, `python -m loom remember "..."`, `python -m loom context <path>`
- [x] Parameterized Cypher only, bounded results with `LIMIT`
- [x] Acceptance: `context loom/db.py` returns importing files, mentioning notes and memories, ordered by distance

### Block 4 - Wrap up

- [x] `scripts/check.py`: assertions for counts, idempotency and query output
- [x] Update README usage section
- [x] Commit on `dev`, run the check, merge into `main`, push both branches

### Definition of done (Day 1)

- [x] `python -m loom ingest` builds the graph from one command
- [x] `python -m loom context <file>` returns connected context
- [x] `data/loom.rl` is committed and inspectable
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
- [x] Visual polish: kind-based clustering (toggle), curved edges, gradient nodes with glow, label pills, radial background

Note: Relate connections are thread-affine, so the API endpoints are `async`
and all queries run on the event-loop thread that opened the connection.

---

## Day 3 - Hybrid retrieval + MCP

- [x] `loom/embed.py`: dependency-free local embedder (hashed words + char trigrams, 128 dims, L2-normalised)
- [x] `loom/schema.py`: `CREATE VECTOR INDEX memory_embedding` (cosine, 128 dims)
- [x] `loom/memory.py`: store `m.embedding = vector(...)` on every memory + `backfill_embeddings`
- [x] `loom/retrieve.py`: `search_memories(query)` and `hybrid_context(key, query)`
- [x] CLI: `python -m loom search "..."` and `python -m loom context <file> --query "..."`
- [x] JSON output for agents: `--json` on `context` and `search`
- [x] `loom/mcp_server.py`: MCP tools `context`, `remember`, `search` (run with `python -m loom mcp`)
- [x] `scripts/check.py`: vector + hybrid assertions

### Definition of done (Day 3)

- [x] A query finds the right memory with the vector index
- [x] Hybrid context merges graph neighbours and vector hits
- [x] A coding agent can call the same tools over MCP

---

## Day 4 - Polish

- [x] UI semantic search: `/api/memories` + memory results in the search box (with score)
- [x] `/health` and `/api/health` endpoints
- [x] Tests for `embed()`: dimensions, L2 normalisation, determinism, no missing memory embeddings
- [x] Demo script draft (`docs/demo-script.md`)
- [x] Migrated the frontend to React + Vite (`web/`), built into `ui/` so judges still run it without Node
- [x] Remember form in the UI (`POST /api/remember`)
- [x] `node_modules` excluded from ingestion
- [x] Richer demo data (`scripts/seed_demo.py`, 10 linked memories)

---

## Day 5 - Installable, agent-native, final pass

Goal: a judge can install Loom once and use it in any project, from the
terminal or from inside a coding agent.

- [x] `pyproject.toml` exposes a global `loom` command (`[project.scripts]`)
- [x] `loom/store.py`: store resolution is `--store`, `LOOM_STORE`, nearest `.loom/loom.rl`, then the demo store
- [x] `loom init`: create `.loom/loom.rl` in any project
- [x] `loom ui`: serve the graph UI for the active store and open a browser
- [x] The built UI ships inside the package (`loom/_webui`), so `pip install` needs no Node
- [x] `loom install-mcp`: register the server in opencode (global + project), Claude Desktop, Cursor
- [x] `scripts/smoke_mcp.py`: spawn `loom mcp`, list tools, call `search`
- [x] `scripts/prune.py` / `prune_skipped.py` / `dedupe_memories.py`: keep the store clean
- [x] Fresh UI screenshot with a selected file (`docs/ui.png`)
- [x] Plain-language context summary in the UI for non-technical users
- [x] Final README pass (use in any project, MCP, how it works)

---

## Lanjutan pasca-hackathon — 2026-12-17 (dikerjakan per task, commit per task, push per fase)

Urutan berdasarkan urgensi. Syarat setiap task: tes terkait hijau sebelum commit; full suite bersih sebelum rilis/merge.

- [x] **T1 — Sisa persiapan publish:** `.claude-plugin/marketplace.json` (repo ini sebagai custom marketplace) + ikon 128px ekstensi VS Code di `package.json`; package ulang `.vsix` (ikon terverifikasi di dalam zip); tes manifest diperluas
- [x] **T2 — Rilis 0.4.5:** bump versi (pyproject + `__init__` + CHANGELOG + README), full suite, build + twine check, tag `v0.4.5`, push, publish PyPI terverifikasi, upgrade `loom` global
  - **Catatan berhenti 2026-12-17 (user ada pertemuan):** bump string versi ke 0.4.5 SUDAH dilakukan di working tree (belum commit): `pyproject.toml`, `loom/__init__.py`, `server.json`, `claude-plugin/.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `gemini-extension/gemini-extension.json`, `vscode-extension/package.json`, `opencode-plugin/package.json` + `package-lock.json`, README (baris expect). **Belum:** restrukturisasi CHANGELOG (heading `[0.4.5]` gagal diedit — entri Added pasca-0.4.4 saat ini salah tempat di bawah heading `[0.4.4]`; saat lanjut, buat heading `[0.4.5] - 2026-12-17` di bawah `[Unreleased]` dan pindahkan entri pasca-0.4.4 ke sana), full suite, build/twine, commit + tag + push, verifikasi PyPI, upgrade global. Setelah itu lanjut T3 (prompt web) lalu T4 (merge `main` + CI).
- [x] **T3 — Prompt update website:** perbarui `PROMPT_UPDATE_WEBSITE.md` ke fakta 0.4.5 (notifikasi + tiket kini boleh diklaim; plugin = bundel siap, listing menunggu akun)
- [ ] **T4 — Merge ke `main`:** fast-forward `dev` → `main`, push, CI hijau di Python 3.11 + 3.12, kembali ke `dev`, working tree bersih
- [ ] **T5 — Ditunda (butuh akun/keputusanmu, dipersiapkan hanya bila diminta):** publish Marketplace VS Code, `mcp-publisher publish`, npm publish plugin OpenCode, listing Claude resmi, arsitektur plugin internal, screencast GIF/video
