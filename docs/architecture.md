# Architecture

## Goal

Answer one question well: **given a file or symbol, which context should an agent see?**

Konteks unifies three context sources into a single Relate graph:

1. **Code** - files and the symbols they define, plus import edges.
2. **Notes** - markdown notes, their wikilinks, and the code they mention.
3. **Memories** - facts an agent learned, attached to the code or topics they are about.

## Graph model

### Nodes

| Label     | Key properties                              | Meaning                          |
| --------- | ------------------------------------------- | -------------------------------- |
| `Project` | `name`                                      | The workspace being indexed      |
| `File`    | `path`, `language`, `size`                   | A source file                    |
| `Symbol`  | `name`, `kind`, `path`                       | A function / class / module      |
| `Note`    | `title`, `path`, `text`                      | A markdown note                  |
| `Memory`  | `text`, `created_at`, `source`               | Something an agent learned       |
| `Topic`   | `name`                                      | A shared concept                 |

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

Every node also gets a deterministic `id` so ingestion is idempotent (`MERGE`, never duplicate).

## Context query

Given a seed node (a file path), traverse outward with a bounded depth and score each
neighbor by the shortest relationship path to the seed:

```
MATCH p = (seed:File {path: $path})-[*1..3]-(ctx)
RETURN labels(ctx)[0] AS kind,
       coalesce(ctx.path, ctx.title, ctx.text, ctx.name) AS label,
       length(p) AS distance
ORDER BY distance, kind
LIMIT 40
```

Direct neighbors win; notes that mention an imported file still surface at distance 2;
memories attached to a symbol defined in the seed file surface at distance 2 as well.

## Relate usage

- **Store:** `data/konteks.rl` (single file) by default.
- **Schema:** uniqueness constraints on node keys + a full-text index for notes and memories.
- **Writes:** one transaction per ingestion run.
- **Reads:** parameterized Cypher only (no string interpolation).
- **Stretch:** `vector()` embeddings on `Memory` plus a vector index for hybrid retrieval.
