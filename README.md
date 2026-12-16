# Loom

A local context graph that connects your code, notes, and agent memories, so an AI agent can retrieve the context that actually matters.

**Website & docs:** https://loom-website-ten.vercel.app/

The name is a nod to a loom: separate threads (code, notes, memories) woven into one fabric of context.

## Use case

Coding agents forget. Every session starts cold, and the useful context is scattered across three places: the repository, design notes, and things the agent learned in earlier sessions. loom ingests all three into one embedded graph and answers a single question: **given this file or symbol, what context should the agent see next?**

The relationships that matter:

- a file `IMPORTS` another file
- a symbol `CALLS` another symbol; a class `INHERITS` its parent
- a test file `TESTS_FOR` the file it exercises; a project `DEPENDS_ON` its packages
- a file `EXPOSES` its HTTP routes
- a note `MENTIONS` a file, symbol, or topic
- a memory is `ABOUT` a file, symbol, or topic
- a topic `LINKS_TO` notes, memories, and code

That is the difference between "similar text" and "connected context": a memory about `db.py` is relevant to `ingest.py` because `ingest.py` imports `db.py`, even if the two texts share no words.

![Loom web UI](docs/ui.png)

## Quickstart (under 5 minutes)

```bash
pip install loom-context-graph        # 1. install
cd path/to/your-project         # 2. go to your project
loom setup                      # 3. init + ingest + register MCP with your agent
loom doctor                     # verify everything (Python, deps, store, MCP)
loom context src/main.py        # ask what context matters for a file
```

`loom setup` creates `.loom/loom.rl`, ingests code and notes, and registers the
`loom` MCP server with every supported agent client it finds (OpenCode,
Claude Desktop, Cursor). Restart your agent afterwards and it can call
`context`, `remember`, and `search` directly. No Node and no server needed —
everything runs locally from the single store file.

## How it uses Relate

- **Mode:** single file (`data/loom.rl`) by default. A directory store is supported with `--store`.
- **Why this mode:** a single portable file is trivial for a judge to inspect, copy, and ship. Relate's write-ahead log keeps it durable while the app runs, and the same file works from the CLI, Python, and the MCP server.
- **What the graph models:** `Project`, `File`, `Symbol`, `Note`, `Memory`, and `Topic` nodes connected by `CONTAINS`, `IMPORTS`, `DEFINES`, `MENTIONS`, `ABOUT`, and `LINKS_TO` relationships.

Relate is used as the embedded engine behind the whole product: schema (constraints and indexes), parameterized statements, multi-hop Cypher traversals, transactions during ingestion, and vector search for memories (stretch goal).

## Setup and run

Prerequisites: Python 3.11+.

### Use it in your own project (global `loom` command)

The fastest path is one command:

```bash
pip install -e path/to/loom      # or: pip install loom-context-graph once published
cd path/to/your-project
loom setup                       # init + ingest + register MCP, then prints the UI URL
loom ui                          # opens http://127.0.0.1:8000
```

`loom setup` creates `.loom/loom.rl`, ingests code and notes, writes the
`loom` entry into every supported agent client (pinning `LOOM_STORE` to this
project's store), and prints the exact command to open the graph UI.

Prefer to run each step yourself?

```bash
loom init                        # creates .loom/loom.rl in this folder
loom ingest . --project my-app
loom context src/main.py
loom ui                          # opens the graph UI for this project
loom install-mcp                 # register the MCP server with your agent
loom watch                       # keep the graph fresh as you edit (Ctrl-C to stop)
loom context src/db.py --impact  # which files transitively depend on this one?
loom report                      # circular imports + orphan files
loom status                      # last ingest + files changed since
loom install-hooks               # optional: re-ingest after every git commit/checkout
loom capture session-transcript.txt   # extract pending memories from an agent transcript
loom capture --commits 20             # ...or from recent commit messages
loom review --accept all              # trust pending captures (hidden from agents until then)
loom forget <memory-id>           # append-only forget (history kept, retrieval stops seeing it)
loom ask "how does src/main.py use src/db.py?"  # onboarding: cited graph evidence, no LLM
loom audit src/db.py              # decision timeline for a file/symbol (oldest first)
loom history loom/db.py           # all memories about a file, any status
```

`loom` picks the store in this order: `--store` flag, the `LOOM_STORE`
environment variable, the nearest `.loom/loom.rl` walking up from the current
directory, then the bundled demo store. Add `.loom/` to your project's
`.gitignore` if you do not want to commit the graph.

### Run this workspace (hackathon demo)

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # macOS / Linux
pip install -r requirements.txt
```

Create the store and load this workspace:

```bash
python -m loom ingest . --project loom
```

Optionally seed the demo memories the demo script uses (idempotent):

```bash
python scripts/seed_demo.py
```

Ask what context is connected to a file:

```bash
python -m loom context loom/db.py
```

Remember something an agent learned, and attach it to code or a topic:

```bash
python -m loom remember "The store lives at data/loom.rl" --about loom/db.py --project loom
```

Run the checks (idempotency + context retrieval):

```bash
python scripts/check.py
```

Run the web UI (the production build ships inside the package as
`loom/_webui`, so no Node needed):

```bash
loom ui                       # opens http://127.0.0.1:8000
# or, from this repo without installing:
uvicorn app.main:app --reload
# open http://127.0.0.1:8000
```

The marketing/docs website lives in its own repository and is deployed at
https://loom-website-ten.vercel.app/ — it is not part of this package.
The graph UI below is the product UI shipped with Loom itself.

Search memories by meaning (vector index):

```bash
python -m loom search "where is the web server"
```

Context plus vector-ranked memories in one ranked list:

```bash
python -m loom context loom/db.py --query "where is the web server"
```

Serve the same tools to a coding agent over MCP (stdio):

```bash
python -m loom mcp
```

The MCP server exposes tools (`context`, `remember`, `search`, plus
`forget`/`history`), resources (`loom://project/summary`,
`loom://pending-review`, `loom://memory/{id}`), and a `loom_context`
prompt that expands a file's trusted context so a fresh agent session
starts warm.
`search` can also span symbols and notes (`documents=true`, or
`loom search "..." --all` on the CLI); `remember` accepts a `confidence`
(0..1) and deduplicates exact/near-identical memories unless forced.

### Embedding backends

Vector search runs over memories, symbols, and notes. The default embedder
is the dependency-free hashed embedder (offline, 128-dim). For semantic
quality, set `LOOM_EMBEDDER=local` (needs `pip install loom-context-graph[local]`)
or `LOOM_EMBEDDER=api` (needs `LOOM_EMBED_API_KEY`), then run
`loom reembed --force` once. Hybrid results are fused with Reciprocal Rank
Fusion and weighted per memory by confidence and recency; retrieval quality
is regression-tested in CI (`scripts/eval_retrieval.py`, Recall@10 ≥ 0.8).

### Register Loom in your agent client

One command writes the server entry into every supported client it finds
(opencode global and per-project, Claude Desktop, Cursor). It merges into the
existing JSON and keeps a `.bak` of the previous file:

```bash
loom install-mcp                # add or update the loom entry
loom install-mcp --store PATH   # pin LOOM_STORE to a specific store
loom install-mcp --dry-run      # show which files would change
```

Restart the client afterwards; the `loom` tools then appear alongside the
built-in ones, so the agent can call `context`, `remember`, and `search`
without you leaving the editor.

Prefer one-click bundles? Plugin/extension bundles for Claude Code
(`claude-plugin/`), Gemini CLI (`gemini-extension/`), OpenCode
(`opencode-plugin/`, native hooks + `/loom-ask`/`/loom-setup` commands),
and VS Code (`vscode-extension/`, Marketplace publish pending) launch
the same MCP server via `uvx --from loom-context-graph loom mcp` — no
prior pip install needed (needs `uv` + Python 3.11+).

### Hosted (team) mode

Run the same server with auth and per-project stores for a team:

```bash
LOOM_REQUIRE_AUTH=1 LOOM_ADMIN_USER=alice LOOM_ADMIN_PASSWORD=... \
LOOM_SERVER_DATA=.loom-server uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Users register/sign in from the UI or `POST /api/auth/login`, create
projects (each gets its own store file under `LOOM_SERVER_DATA/projects/`),
and invite members. Share links (`POST /api/projects/{id}/shares`) give
read-only graph/context access. Local machines sync explicitly:

```bash
loom push --url https://loom.example.com --token $LOOM_TOKEN --project <hosted-project-id>
loom pull --url https://loom.example.com --token $LOOM_TOKEN --project <hosted-project-id>
```

Optional: `LOOM_GITHUB_WEBHOOK_SECRET` + `LOOM_GITHUB_TOKEN` enable the
`/api/webhooks/github` PR impact comments (dry-run unless
`LOOM_GITHUB_COMMENT=1`). The same webhook also ingests PR/issue text
(title, body, reviews, comments) as **pending** memories anchored to the
changed files — invisible until accepted via `loom review`; disable with
`LOOM_GITHUB_INGEST=0`. GitLab works the same way via
`/api/webhooks/gitlab` (`LOOM_GITLAB_WEBHOOK_TOKEN` header check,
`LOOM_GITLAB_TOKEN` for API fetch/comment, `LOOM_GITLAB_COMMENT=1` to
post MR impact notes, `LOOM_GITLAB_INGEST=0` to disable ingest) with the
project's `gitlab_repo` set at create/PATCH time. Tickets work too: Jira/Linear issue webhooks POST to
`/api/webhooks/tickets?project=<id>` (header `X-Loom-Ticket-Token` =
`LOOM_TICKET_WEBHOOK_TOKEN`) and ingest the same pending way.
Set `LOOM_NOTIFY_WEBHOOK_URL` to a Slack/Discord-compatible incoming webhook
to get a best-effort ping whenever webhook ingest stores pending
memories.
`LOOM_MAX_PROJECTS_PER_USER` and
`LOOM_MAX_MEMORIES_PER_PROJECT` set quotas. Without `LOOM_REQUIRE_AUTH`
the server behaves exactly like the local single-user demo.

## How it works

1. **Ingest** (`loom ingest`) walks the repo and merges `Project`, `File`, and `Symbol` nodes, resolving Python imports with the `ast` module into `IMPORTS` edges. It then reads every note — markdown, plain-text transcripts/ticket exports (`.txt`), email exports (`.eml`), and PDFs (optional `pip install loom-context-graph[pdf]`) — into `Note` nodes, turning wikilinks into `LINKS_TO` and code paths into `MENTIONS`.
2. **Remember** (`loom remember`) writes a `Memory` node with a 128-dimension embedding and links it to the files, symbols, or topics it is about.
3. **Query** (`loom context`) traverses outward from a seed node with a bounded depth and ranks every neighbour by its shortest relationship path, so each hit comes with a distance and a reason rather than a bare similarity score.
4. **Fuse** (`--query`) merges the graph neighbours with vector-ranked memories into one ranked list.

The same four steps are available as a CLI, an HTTP API, a web UI, and three MCP tools, all reading one `data/loom.rl` file.

## Where the data lives

`data/loom.rl` — a single Relate store file, committed to this repository so judges can inspect it without running anything.

## Project layout

```
loom/               Python package (ingestion, graph queries, CLI)
  _webui/           Built product UI shipped with the package
app/                FastAPI app serving the graph API and UI
scripts/            Smoke test, checks, store prune, PDF builder
docs/               Architecture, blueprint, demo script
data/               The persistent Relate store (demo)
```

## Troubleshooting

### `loom --version` fails with "the following arguments are required: command"

That error means the `loom` on your PATH is **not** this package. An unrelated
PyPI project literally named `loom` (a Fabric/Puppet deployment tool, version
0.0.x) ships its own `loom` command and top-level `loom` package, and the two
installs cannot coexist in one Python — the foreign script wins the PATH and
the packages overwrite each other's files. `loom doctor` reports this as a
failing `name-collision` check when it can run. Fix:

```bash
python -m pip uninstall loom                              # the unrelated package
python -m pip install --force-reinstall loom-context-graph
loom --version                                            # expect: loom 0.4.4
```

On Windows, `where loom` should list the `Scripts` directory of the Python
you installed into first (`which loom` on POSIX). Working in a virtualenv?
Activate it first — its `loom` takes precedence over any global one:
`.venv\Scripts\Activate.ps1` (Windows) or `source .venv/bin/activate`.

Stale leftovers of older installs (e.g. a distribution still named
`loom-context` from before the rename to `loom-context-graph`) cause the
same symptoms; `loom doctor` flags the version/metadata mismatch, and the
`--force-reinstall` above clears it.

## License

MIT
