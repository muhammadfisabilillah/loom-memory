"""Store and link agent memories in the Loom graph.

Lifecycle: every memory carries a `confidence` (0..1, default 1.0).
Duplicates (exact or near-identical embedding) are detected before insert
and returned instead of creating a second node. A new memory that strongly
resembles — but negates — an existing memory about the same target marks
both with `contradicts_with` so agents can surface the conflict instead of
silently trusting one side.
"""

from __future__ import annotations

import argparse
import re
import uuid
from datetime import datetime, timezone

from .db import connect
from .embed import embed_text, get_embedder, vector_call
from .schema import ensure_schema

# Strong negations only: modals like "must"/"always" appear on both sides of
# a contradiction and would mask the xor check in _mark_contradictions.
NEGATIONS = {"not", "never", "no", "avoid", "disable", "without"}
_TOKEN = re.compile(r"[a-z0-9_]+")


def _tokens(text: str) -> set[str]:
    return set(_TOKEN.findall(text.lower()))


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


def _find_duplicate(db, text: str, vector: list[float]) -> str | None:
    """Id of an existing memory with the same (or near-identical) text."""
    rows = list(db.execute(
        "MATCH (m:Memory) WHERE toLower(m.text) = $text RETURN m.id AS id LIMIT 1",
        {"text": text.strip().lower()},
    ))
    if rows:
        return rows[0]["id"]
    try:
        dim = len(vector)
        hits = list(db.execute(
            f"MATCH (m:Memory) SEARCH m IN (VECTOR INDEX memory_embedding FOR $q LIMIT 3) "
            f"SCORE AS score RETURN m.id AS id, score AS score ORDER BY score DESC",
            {"q": vector},
        ))
    except Exception:
        return None
    for hit in hits:
        if hit["score"] is not None and hit["score"] >= 0.98:
            return hit["id"]
    return None


def _mark_contradictions(db, memory_id: str, text: str, about: list[str]) -> str | None:
    """Flag memories about the same target that resemble but negate this one."""
    mine = _tokens(text)
    contradicted: str | None = None
    for ref in about:
        rows = list(db.execute(
            "MATCH (m:Memory)-[:ABOUT]->(n) "
            "WHERE n.path = $ref OR n.name = $ref OR n.title = $ref "
            "RETURN m.id AS id, m.text AS text",
            {"ref": ref},
        ))
        for row in rows:
            if row["id"] == memory_id:
                continue
            other = _tokens(row["text"] or "")
            if not mine or not other:
                continue
            jaccard = len(mine & other) / len(mine | other)
            negates = bool(mine & NEGATIONS) != bool(other & NEGATIONS)
            if jaccard >= 0.5 and negates:
                db.execute(
                    "MATCH (a:Memory {id: $a}), (b:Memory {id: $b}) "
                    "SET a.contradicts_with = $b, b.contradicts_with = $a",
                    {"a": memory_id, "b": row["id"]},
                )
                contradicted = row["id"]
    return contradicted


def remember(
    db,
    text: str,
    about: list[str] | None = None,
    source: str = "cli",
    project: str | None = None,
    confidence: float = 1.0,
    dedupe: bool = True,
    embedder=None,
) -> dict:
    """Create a Memory node and attach it to files, symbols, notes, or topics.

    With `dedupe`, an exact/near duplicate returns the existing memory id
    with `deduped: True` instead of inserting a second node.
    """
    embedder = embedder or get_embedder()
    vector = embedder.embed(text)
    if dedupe:
        existing = _find_duplicate(db, text, vector)
        if existing:
            return {"id": existing, "deduped": True, "node": 0, "topic": 0}

    confidence = max(0.0, min(1.0, float(confidence)))
    memory_id = f"memory_{uuid.uuid4().hex[:16]}"
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    db.execute(
        "MERGE (m:Memory {id: $id}) "
        "SET m.text = $text, m.created_at = $created_at, m.source = $source, "
        f"m.confidence = $confidence, m.embedding = {vector_call(len(vector))}",
        {
            "id": memory_id,
            "text": text,
            "created_at": created_at,
            "source": source,
            "confidence": confidence,
            "embedding": vector,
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

    contradicted = _mark_contradictions(db, memory_id, text, about or [])
    return {
        "id": memory_id, "created_at": created_at, **linked,
        "confidence": confidence, "contradicts_with": contradicted,
    }


def backfill_embeddings(db, embedder=None) -> int:
    """Give every memory written before vector search existed an embedding."""
    embedder = embedder or get_embedder()
    rows = list(
        db.execute("MATCH (m:Memory) WHERE m.embedding IS NULL RETURN m.id AS id, m.text AS text")
    )
    for row in rows:
        vector = embedder.embed(row["text"] or "")
        db.execute(
            f"MATCH (m:Memory {{id: $id}}) SET m.embedding = {vector_call(len(vector))}",
            {"id": row["id"], "embedding": vector},
        )
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Remember something in Loom.")
    parser.add_argument("text", help="what to remember")
    parser.add_argument("--about", action="append", default=[])
    parser.add_argument("--source", default="cli")
    parser.add_argument("--project", default=None)
    parser.add_argument("--confidence", type=float, default=1.0)
    parser.add_argument("--force", action="store_true", help="skip duplicate detection")
    args = parser.parse_args()

    db = connect()
    ensure_schema(db)
    result = remember(db, args.text, args.about, args.source, args.project,
                      confidence=args.confidence, dedupe=not args.force)
    suffix = " (duplicate, not stored)" if result.get("deduped") else ""
    print(f"remembered {result['id']} ({result['node']} nodes, {result['topic']} topics){suffix}")


if __name__ == "__main__":
    main()
