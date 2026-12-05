"""Hybrid retrieval: graph context plus vector similarity over memories."""

from __future__ import annotations

from .context import context_for
from .embed import embed


def search_memories(db, query: str, limit: int = 10) -> list[dict]:
    """Return the memories nearest to a query, using the vector index."""
    limit = max(1, min(int(limit), 50))
    return list(
        db.execute(
            """
            MATCH (m:Memory)
            SEARCH m IN (VECTOR INDEX memory_embedding FOR $q LIMIT $k) SCORE AS score
            RETURN m.id AS id, m.text AS text, m.created_at AS created_at, score AS score
            ORDER BY score DESC
            """,
            {"q": embed(query), "k": limit},
        )
    )


def hybrid_context(
    db,
    key: str,
    query: str,
    depth: int = 3,
    limit: int = 40,
    memory_limit: int = 10,
) -> list[dict]:
    """Merge graph neighbours with vector-ranked memories into one ranked list."""
    rows = context_for(db, key, depth, limit)
    seen = {(row["kind"], row["key"]) for row in rows}

    for memory in search_memories(db, query, memory_limit):
        node_key = memory["id"]
        if ("Memory", node_key) in seen:
            continue
        seen.add(("Memory", node_key))
        rows.append(
            {
                "kind": "Memory",
                "key": node_key,
                "label": memory["text"],
                "distance": 0,
                "via": ["VECTOR"],
                "score": memory["score"],
            }
        )

    rows.sort(key=lambda row: (row["distance"], row["kind"], str(row["label"])))
    return rows
