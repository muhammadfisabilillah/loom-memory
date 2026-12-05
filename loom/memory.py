"""Store and link agent memories in the Loom graph."""

from __future__ import annotations

import argparse
import uuid
from datetime import datetime, timezone

from .db import connect
from .embed import DIM, embed
from .schema import ensure_schema


def _link_about(db, memory_id: str, ref: str) -> str:
    """Link a memory to the best matching node, or create a Topic."""
    row = list(
        db.execute(
            "MATCH (n) WHERE n.path = $ref OR n.name = $ref OR n.title = $ref "
            "RETURN count(n) AS n",
            {"ref": ref},
        )
    )[0]
    if row["n"]:
        db.execute(
            "MATCH (m:Memory {id: $mid}), (n) "
            "WHERE n.path = $ref OR n.name = $ref OR n.title = $ref "
            "MERGE (m)-[:ABOUT]->(n)",
            {"mid": memory_id, "ref": ref},
        )
        return "node"

    db.execute("MERGE (t:Topic {name: $ref})", {"ref": ref})
    db.execute(
        "MATCH (m:Memory {id: $mid}), (t:Topic {name: $ref}) "
        "MERGE (m)-[:ABOUT]->(t)",
        {"mid": memory_id, "ref": ref},
    )
    return "topic"


def remember(
    db,
    text: str,
    about: list[str] | None = None,
    source: str = "cli",
    project: str | None = None,
) -> dict:
    """Create a Memory node and attach it to files, symbols, notes, or topics."""
    memory_id = f"memory_{uuid.uuid4().hex[:16]}"
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    db.execute(
        "MERGE (m:Memory {id: $id}) "
        "SET m.text = $text, m.created_at = $created_at, m.source = $source, "
        "m.embedding = vector($embedding, 128, FLOAT32)",
        {
            "id": memory_id,
            "text": text,
            "created_at": created_at,
            "source": source,
            "embedding": embed(text, DIM),
        },
    )

    if project:
        db.execute(
            "MATCH (m:Memory {id: $mid}), (p:Project {name: $project}) "
            "MERGE (m)-[:FROM]->(p)",
            {"mid": memory_id, "project": project},
        )

    linked = {"node": 0, "topic": 0}
    for ref in about or []:
        linked[_link_about(db, memory_id, ref)] += 1

    return {"id": memory_id, "created_at": created_at, **linked}


def backfill_embeddings(db) -> int:
    """Give every memory written before vector search existed an embedding."""
    rows = list(
        db.execute(
            "MATCH (m:Memory) WHERE m.embedding IS NULL RETURN m.id AS id, m.text AS text"
        )
    )
    for row in rows:
        db.execute(
            "MATCH (m:Memory {id: $id}) SET m.embedding = vector($embedding, 128, FLOAT32)",
            {"id": row["id"], "embedding": embed(row["text"] or "", DIM)},
        )
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Remember something in Loom.")
    parser.add_argument("text", help="what to remember")
    parser.add_argument("--about", action="append", default=[], help="file, symbol, note, or topic")
    parser.add_argument("--source", default="cli")
    parser.add_argument("--project", default=None)
    args = parser.parse_args()

    db = connect()
    ensure_schema(db)
    result = remember(db, args.text, args.about, args.source, args.project)
    print(f"remembered {result['id']} ({result['node']} nodes, {result['topic']} topics)")


if __name__ == "__main__":
    main()
