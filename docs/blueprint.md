# Loom - Blueprint

**A local context graph that connects your code, notes, and agent memories, so an AI agent retrieves the context that actually matters.**

> The name is a nod to a loom: separate threads (code, notes, memories) woven into one fabric of context. The product is language- and country-agnostic.

---

## 1. The problem

Coding agents forget. Every session starts cold, and the context that would make an agent useful is scattered across three places:

- the **repository** (what imports what, where a symbol is defined),
- **design notes** (why a decision was made, what a module is for),
- **earlier sessions** (what the agent already learned).

Most agent memory today is flat: embed text, search for similar text. That loses the structure that makes context relevant. A memory about `db.py` matters to `ingest.py` because `ingest.py` imports `db.py` - even when the two texts share no words.

## 2. The idea

loom ingests those three sources into one embedded graph and answers a single question:

> **Given this file or symbol, what context should the agent see next?**

Retrieval follows relationships, not just text similarity. The result is a ranked, explainable context pack: this file is relevant because it imports the seed; this note is relevant because it mentions a symbol defined there; this memory is relevant because it is attached to the same topic.

## 3. Who it is for

- Developers using coding agents who want context that follows the codebase.
- Teams that want their context **local-first** - no server, no data leaving the machine.
- Agent builders who want a small, embeddable context store they can query over CLI, HTTP, or MCP.

## 4. What makes it different

| Typical agent memory | Loom |
| --- | --- |
| Flat vector store | Property graph + relationships |
| "Similar text" | "Connected context", with a reason for each hit |
| Cloud service | Embedded, single portable store file |
| Opaque ranking | Explainable distance and path |

## 5. Product surface

1. **CLI** - `loom ingest`, `loom remember`, `loom context <file>`.
2. **Web UI** - interactive graph view plus a context panel: click a file, see what connects to it and why.
3. **Agent interface** (stretch) - an MCP tool exposing `context_for(path)` so any coding agent can call it.

## 6. Graph model

### Nodes

| Label | Key properties | Meaning |
| --- | --- | --- |
| `Project` | `name` | The workspace being indexed |
| `File` | `path`, `language`, `size` | A source file |
| `Symbol` | `name`, `kind`, `path` | A function, class, or module |
| `Note` | `title`, `path`, `text` | A markdown note |
| `Memory` | `text`, `created_at`, `source` | Something an agent learned |
| `Topic` | `name` | A shared concept |

### Relationships

```
(:Project)-[:CONTAINS]->(:File)
(:File)-[:IMPORTS]->(:File)
(:File)-[:DEFINES]->(:Symbol)
(:Note)-[:MENTIONS]->(:File|:Symbol|:Topic)
(:Note)-[:LINKS_TO]->(:Note)
(:Memory)-[:ABOUT]->(:File|:Symbol|:Topic)
(:Memory)-[:FROM]->(:Project)
```

Every node carries a deterministic `id`, so ingestion is idempotent: `MERGE`, never duplicate.

## 7. Architecture

```
  code        notes        memories
    |           |             |
    v           v             v
 ingest_repo  ingest_notes  memory.py
    \           |             /
     \          v            /
      +--> Relate store <---+          data/loom.rl
           (Cypher graph)
                |
                v
         context.py  (multi-hop ranking)
           /        \
          v          v
       CLI          FastAPI + web UI
                       |
                       v
                 agent (MCP, stretch)
```

- **Storage:** Relate, embedded, single file `data/loom.rl`.
- **Writes:** one transaction per ingestion run, parameterized Cypher.
- **Reads:** bounded multi-hop traversal, `LIMIT` always applied.

## 8. How Relate is used

| Capability | Where it is used |
| --- | --- |
| Embedded engine | The whole product runs in-process, no server |
| Single-file store | `data/loom.rl`, portable and inspectable by judges |
| Cypher | Schema, ingestion, multi-hop context queries |
| Constraints and indexes | Uniqueness on node keys, full-text on notes and memories |
| Transactions | Consistent ingestion of code, notes, and memories |
| Vector search (stretch) | Hybrid ranking for memories |
| MCP / HTTP (stretch) | Expose context to external agents |

## 9. Query strategy

Given a seed node (a file path), traverse outward with a bounded depth and score each neighbour by the shortest relationship path:

```cypher
MATCH p = (seed:File {path: $path})-[*1..3]-(ctx)
RETURN labels(ctx)[0] AS kind,
       coalesce(ctx.path, ctx.title, ctx.text, ctx.name) AS label,
       length(p) AS distance
ORDER BY distance, kind
LIMIT 40
```

Direct neighbours win. A note that mentions an imported file still surfaces at distance 2. A memory attached to a symbol defined in the seed file surfaces at distance 2 as well.

## 10. Demo plan (2 minutes)

1. **0:00-0:20** - Problem: agents forget, context is scattered.
2. **0:20-0:50** - `loom ingest` on a real open-source repo; show the graph growing in the UI.
3. **0:50-1:20** - Click a file: show importing files, mentioning notes, and a memory - each with a reason and distance.
4. **1:20-1:40** - Add a memory live (`loom remember`), re-query, see it appear.
5. **1:40-2:00** - Show the single store file, the README, and the Relate-powered stack. Close on the pitch.

## 11. Roadmap

| Day | Date | Goal |
| --- | --- | --- |
| 1 | Dec 5 | Core graph + context query (vertical slice) |
| 2 | Dec 6 | Web UI (FastAPI + graph view) |
| 3 | Dec 7 | Hybrid retrieval (vector search) + MCP tool |
| 4 | Dec 8 | Polish: sample data, tests, error handling |
| 5 | Dec 9 | Final README, screenshots, demo script |
| 6 | Dec 10 | Record demo video, submit on Devpost |
| buffer | Dec 11 | Fixes only |

Deadline: **Dec 11, 2026 18:00 PST**, which is **Dec 12, ~09:00 WIB**.

## 12. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Scope too wide | One use case; stretch features are explicitly optional |
| `main` broken near deadline | Work on `dev`; merge only verified milestones |
| Judges cannot run it | One-command setup, committed store, clear README |
| LLM dependency | Core works without any LLM; keys are optional and documented |
| Windows-only quirks | Plain Python, no platform-specific code |

## 13. Definition of success

- A judge can clone, install, ingest, and query in under five minutes.
- The graph is visible and explainable in the UI.
- Every context result has a reason: a path, a distance, a relationship.
- `data/loom.rl` is committed and inspectable without running anything.
