# Changelog

All notable changes to Loom are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.4.5] - 2026-12-17

### Added

- MCP registry prep: `server.json` at the repo root (io.github namespace,
  PyPI package, stdio transport) ready for `mcp-publisher` once the
  maintainer logs in; Claude plugin gains a SessionStart status hook;
  generated terminal demo asset `docs/demo/loom-demo.svg`
  (`scripts/make_demo_svg.py`) plus GIF recording notes.
- OpenCode native plugin (`opencode-plugin/`, V2 server API): registers
  the `loom` MCP server, adds `/loom-ask` and `/loom-setup` commands,
  injects a one-line graph summary into the system context once per
  session, and can capture session transcripts on idle
  (`captureOnIdle: true`, landing as pending memories). Typechecks
  against `@opencode/plugin`; npm publishing still pending.
- Plugin bundles: Claude Code plugin (`claude-plugin/`: manifest +
  `.mcp.json` + `/loom:ask` & `/loom:setup` commands) and Gemini CLI
  extension (`gemini-extension/`: `gemini-extension.json` + context
  file), both launching the MCP server via
  `uvx --from loom-context-graph loom mcp` so no prior pip install is
  needed (smoke-tested against the published package). VS Code extension
  gains `ask`/`audit`/`setup` commands and Marketplace-ready packaging
  (publish itself still needs the publisher account).
- Ticket webhooks: `POST /api/webhooks/tickets?project=<id>` accepts Jira
  (ADF or plain-text descriptions) and Linear `Issue` payloads behind
  `X-Loom-Ticket-Token` (`LOOM_TICKET_WEBHOOK_TOKEN`), ingesting them as
  pending memories (`capture:jira-ticket` / `capture:linear-ticket`).
  Receiver-side only — API polling is deliberately not built in.
- Hosted notifications: when webhook ingest stores pending memories,
  a best-effort POST (`{"text": ...}`, Slack/Discord-compatible) goes to
  `LOOM_NOTIFY_WEBHOOK_URL`; failures never affect the webhook response
  (`notified` reports the outcome). No built-in SMTP — point the URL at
  your own mail/chat relay.
- Claude Code custom marketplace (`.claude-plugin/marketplace.json` at the
  repo root, pointing at `./claude-plugin`) and a generated 128px VS Code
  extension icon; publishing/listings still await maintainer accounts.

## [0.4.4] - 2026-12-16

### Added

- GitLab parity: `/api/webhooks/gitlab` verifies `X-Gitlab-Token`,
  posts MR impact analysis (dry-run unless `LOOM_GITLAB_COMMENT=1`), and
  ingests MR/issue text as pending memories (`capture:gitlab-mr` /
  `capture:gitlab-issue`, refs like `group/demo!5`); projects gain a
  `gitlab_repo` field settable at create/PATCH time. Disable ingest with
  `LOOM_GITLAB_INGEST=0`.
- GitHub webhook deepening: PR and issue text (title, body, review and
  issue comments when a token is configured) now ingests as pending
  memories with `capture:github-pr` / `capture:github-issue` provenance
  and a `source_ref` like `octo/demo#7`, anchored to mentioned or changed
  files; redelivery dedupes. Disable with `LOOM_GITHUB_INGEST=0`.
- `loom doctor` update check (opt-in, `LOOM_CHECK_UPDATES=1`): compares the
  running version against PyPI (3s timeout, cached nowhere, silent-by-default
  so offline use is unaffected) and warns with the exact upgrade command.
- Publish workflow now refuses to upload when the git tag, `pyproject.toml`
  version, and `loom.__version__` disagree.

### Fixed

- `loom ask` anchors no longer match substrings inside other words
  (a symbol named `me` matched Indonesian `memakainya`, `db` matched
  inside `db.py`): bare names need a whole-token match and length ≥ 3,
  and anchors subsumed by a longer anchor are dropped.

## [0.4.3] - 2026-12-15

### Added

- Terminal styling for human-readable CLI output (`ask`, `context`,
  `search`, `audit`, `doctor`, `history`): bold cyan headers, per-kind
  colours, dim citations, coloured scores and doctor statuses. Stdlib
  ANSI only — enabled only on a real TTY, disabled by `--no-color`,
  `NO_COLOR`, or `TERM=dumb`; `--json` and piped output unchanged.

## [0.4.2] - 2026-12-15

### Fixed

- Bare `loom ask` no longer dumps argparse usage: the question is now
  optional — on a terminal it prompts (`question: ...`), a piped line is
  used as the question, and empty input exits 2 with a one-line example.

## [0.4.1] - 2026-12-15

### Added (Fase 7 partial: onboarding, audit, non-code ingest)

- `loom ask "<question>"` onboarding mode: answers a free-text codebase
  question with evidence where every item carries a citation — the graph
  path it was reached by, or a VECTOR marker for semantic-only hits.
  Unanchored questions say so instead of pretending to be grounded.
  No LLM is involved; Loom stays the context provider. Also exposed as
  the sixth MCP tool, `ask`.
- `loom audit [file|symbol] [--kind decision|constraint|fact]`:
  chronological (oldest-first) timeline of memory events — created,
  contradiction-flagged, reviewed — for compliance-style questions.
- Non-code ingest: `.txt` (transcripts/ticket exports), `.eml` (email
  exports, Subject becomes the note title), and `.pdf` (new optional
  `[pdf]` extra, `pypdf`) now ingest as `Note` nodes alongside markdown,
  with the same LINKS_TO/MENTIONS linking and delete-pruning. PDFs are
  skipped (and counted) when the extra is not installed.

### Fixed

- `loom doctor` now detects a broken install caused by the unrelated PyPI
  package also named `loom`: new `name-collision` check (fail, with the
  `pip uninstall loom` fix), a `package` check for stale/missing
  `loom-context-graph` metadata vs the running code version, and a
  `loom-command` check that the `loom` on PATH belongs to this environment.
  Previously a shadowed `loom` binary made `loom --version` fail with
  "the following arguments are required: command" with no diagnostic.

## [0.4.0] - 2026-12-14

### Added (Fase 6: hosted/team mode)

- Optional hosted mode (`LOOM_REQUIRE_AUTH=1`): PBKDF2 password accounts,
  Bearer session tokens, per-project Relate stores with membership roles
  (owner/admin/member), project switcher + login in the web UI.
- Read-only share links for graph/context, whole-store export/import
  (zip), and `loom push`/`loom pull` sync (local store stays source of
  truth; previous copies kept as `.bak` on both sides).
- GitHub `pull_request` webhook (HMAC-verified) posting Loom impact
  comments for changed files — dry-run unless `LOOM_GITHUB_COMMENT=1`.
- Audit log (auth, project/member/share changes, writes, exports,
  webhooks) with `/api/admin/stats` + `/api/admin/audit`; quotas via
  `LOOM_MAX_PROJECTS_PER_USER` / `LOOM_MAX_MEMORIES_PER_PROJECT`.
- Server connections now run on a single worker thread (Relate
  connections are thread-affine and single-open per store file), which
  also fixes hosted use under multi-threaded ASGI test clients.
- Local single-user mode is unchanged when auth is not required.

## [0.3.0] - 2026-12-13

### Added (Fase 5: agent-native capture and review)

- `loom capture` extracts decision/constraint/fact candidates from a
  transcript file (or stdin) or `--commits N` git history, storing them as
  pending memories (`capture:transcript` / `capture:git`).
- Review queue: `loom review` (+ `/api/review` and a UI panel) accepts or
  rejects pending memories; retrieval hides pending/rejected/forgotten
  memories unless explicitly requested (`include_pending`).
- MCP resources (`loom://project/summary`, `loom://pending-review`,
  `loom://memory/{id}`), prompt `loom_context` (session-start auto-inject),
  tools `forget` (append-only) and `history`.
- `loom forget` / `loom history` CLI.
- VS Code extension scaffold (`vscode-extension/`): context panel for the
  active file, capture/review commands (compiles; not yet on Marketplace).

### Added (Fase 4: graph depth & multi-language)

- Tree-sitter parsing for Go, Rust, Java, and JS/TS (extra:
  `loom-context-graph[treesitter]`; regex fallbacks keep symbols/imports
  working without the grammars). Python keeps its AST parser, now also
  extracting calls, inheritance, and HTTP routes.
- New relationships: `CALLS` (symbol→symbol, resolved same-file → imported
  → unique-global, inherited-method aware), `INHERITS`, `TESTS_FOR`
  (naming-convention test files), `DEPENDS_ON` (Project→Package from
  `pyproject.toml`/`package.json`), `EXPOSES`/`HANDLES` (File/Symbol→Route).
- `Route` nodes for HTTP endpoints (FastAPI/Flask decorators, Express-style
  calls, Go `HandleFunc`, Java mapping annotations); config files are
  flagged with `File.is_config`.
- `loom context --impact` (MCP `context(impact=true)`): transitive
  dependents over reverse IMPORTS+CALLS with depth.
- `loom report` + `GET /api/report` + UI panel: circular imports and
  orphan files.

### Added (Fase 3: retrieval quality)

- Pluggable embedders (`LOOM_EMBEDDER=hash|local|api`); `hash` default is
  unchanged and offline, `local` uses sentence-transformers, `api` uses an
  OpenAI-compatible endpoint (stdlib HTTPS). Vector indexes are created at
  the active backend's dimension (`LOOM_EMBED_DIM` overrides for hash).
- Embeddings for Symbol and Note nodes (new `symbol_embedding` /
  `note_embedding` indexes); semantic search spans memories + symbols +
  notes (`loom search --all`, MCP `search(documents=true)`, `/api/semantic`).
- Hybrid reranking via Reciprocal Rank Fusion across graph/vector lists,
  with per-memory confidence and recency weights; every result carries `score`.
- Memory lifecycle: `confidence` property, exact/near-duplicate detection
  on `remember` (returns the existing id; `--force` bypasses), and
  contradiction flagging (`contradicts_with`) for similar-but-negated
  memories about the same target.
- `loom reembed` (idempotent backfill; `--force` after backend switches).
- Retrieval benchmark `scripts/eval_retrieval.py` over `eval/queries.json`,
  wired into CI: Recall@10 0.929 / MRR 0.782 at introduction (gate ≥ 0.8).

### Added

- `loom watch` — polling watcher (stdlib only, debounced) that re-ingests
  changed files incrementally while you work.
- `loom status` + `GET /api/status` — graph counts, `last_ingest_at`, and
  pending (new/modified/deleted) files; the web UI shows a freshness badge.
- `loom install-hooks` — git `post-commit`/`post-checkout` hooks that
  re-ingest the project (never fail the git operation).

### Changed

- Ingestion is incremental-capable (`only=` paths) and reconciling:
  deleted files/notes and stale symbols/imports/links are pruned instead of
  lingering as ghost nodes; edges of renamed files are migrated to the new
  path by symbol overlap + size.
- File nodes now store `mtime` (ns) and the Project node stores
  `last_ingest_at`.

## [0.2.0] - 2026-12-13

First standalone release track after the hackathon: everything needed for a
stranger to install Loom from PyPI and get value in under five minutes.

### Added

- `loom doctor` — checks Python version, dependencies, store/graph state, MCP
  client registration, and the `loom` command; every problem prints the exact
  fix command (`loom/doctor.py`). `--json` output supported.
- `loom --version`.
- GitHub Actions CI: unit tests, graph checks, MCP smoke test, and wheel build
  on Python 3.11–3.12.
- GitHub Actions publish workflow (PyPI trusted publishing on `v*` tags).
- Unit tests under `tests/` (run with `python -m unittest discover`).
- PyPI metadata in `pyproject.toml` (project URLs, classifiers).

### Fixed

- Ingestion now tolerates UTF-8 BOMs (`utf-8-sig`) in Python/JS/TS sources and
  notes; BOM files from Windows editors were previously skipped silently.

### Changed

- Version bumped to `0.2.0` everywhere (`pyproject.toml`, `loom/__init__.py`,
  FastAPI app version).
- Distribution name is `loom-context-graph`: `loom-context` was already registered on
  PyPI by another project and `loom-graph` normalizes to the existing
  `loomgraph`, so the trusted publisher was configured for a screened free
  name instead.

### Notes

- Publishing to PyPI still requires a one-time trusted-publisher setup on
  pypi.org for this repository; see `.github/workflows/publish.yml`.
