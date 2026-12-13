"""Seed the demo store with the memories used in the demo script.

Idempotent: each memory is keyed by a deterministic id, so re-running the
script does not create duplicates.
"""

from __future__ import annotations

import hashlib
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from loom.db import connect
from loom.embed import DIM, embed
from loom.memory import _link_about
from loom.schema import ensure_schema

PROJECT = "loom"

MEMORIES = [
    (
        "loom/db.py",
        "The Relate store lives at data/loom.rl and is opened by loom/db.py",
        ["loom/db.py"],
    ),
    (
        "app/main.py",
        "The web UI and graph API are served by FastAPI from app/main.py",
        ["app/main.py"],
    ),
    (
        "loom/embed.py",
        "Vector search uses a 128-dimension hashing embedder in loom/embed.py",
        ["loom/embed.py"],
    ),
    (
        "web/",
        "The React dashboard lives in web/ and is built into ui/ with Vite",
        ["web/src/App.jsx"],
    ),
    (
        "loom/context.py",
        "Context is ranked by the shortest relationship path, so each hit has a reason, not just a score",
        ["loom/context.py", "context ranking"],
    ),
    (
        "loom/ingest_repo.py",
        "Ingestion walks the repo and resolves Python imports with the ast module into IMPORTS edges",
        ["loom/ingest_repo.py", "ingestion"],
    ),
    (
        "loom/ingest_notes.py",
        "Markdown notes become Note nodes; wikilinks become LINKS_TO and code mentions become MENTIONS",
        ["loom/ingest_notes.py", "notes"],
    ),
    (
        "loom/mcp_server.py",
        "Any coding agent can call context, remember, and search over MCP with python -m loom mcp",
        ["loom/mcp_server.py", "mcp"],
    ),
    (
        "loom/store.py",
        "The loom command is pip-installable and picks a per-project store under .loom/loom.rl",
        ["loom/store.py", "cli"],
    ),
    (
        "loom/retrieve.py",
        "Hybrid context fuses graph neighbours with vector-ranked memories in loom/retrieve.py",
        ["loom/retrieve.py", "retrieval"],
    ),
]


def main() -> int:
    db = connect()
    ensure_schema(db)
    db.execute("MERGE (p:Project {name: $name})", {"name": PROJECT})

    created = 0
    for stable, text, about in MEMORIES:
        digest = hashlib.sha1(stable.encode("utf-8")).hexdigest()[:16]
        memory_id = f"memory_demo_{digest}"
        exists = list(
            db.execute(
                "MATCH (m:Memory {id: $id}) RETURN count(m) AS n", {"id": memory_id}
            )
        )[0]["n"]
        if exists:
            continue
        vector = embed(text, DIM)
        db.execute(
            "MERGE (m:Memory {id: $id}) "
            "SET m.text = $text, m.created_at = $created_at, m.source = 'demo', "
            "m.confidence = 1.0, "
            f"m.embedding = vector($embedding, {len(vector)}, FLOAT32)",
            {
                "id": memory_id,
                "text": text,
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "embedding": vector,
            },
        )
        db.execute(
            "MATCH (m:Memory {id: $mid}), (p:Project {name: $project}) "
            "MERGE (m)-[:FROM]->(p)",
            {"mid": memory_id, "project": PROJECT},
        )
        for ref in about:
            _link_about(db, memory_id, ref)
        created += 1

    total = list(db.execute("MATCH (m:Memory) RETURN count(m) AS n"))[0]["n"]
    print(f"seeded {created} memories ({total} total)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
