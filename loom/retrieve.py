"""Hybrid retrieval: graph context plus vector-ranked nodes, reranked.

Ranking (Fase 3): Reciprocal Rank Fusion over the three ranked lists
(graph neighbours, vector memories, vector documents). A hit's `score` is
61 * sum(1 / (60 + rank_in_list)) across the lists it appears in, so a
top-ranked hit in one list scores ≈ 1.0 and a hit strong in two lists
scores higher still. Memory hits are weighted by
(0.7 + 0.3*confidence) * (0.85 + 0.15*recency) — see below. RRF keeps a
query's best semantic hit from being crowded out by the many distance-1
graph neighbours, which a raw weighted sum of incomparable scales does.

Memory modifiers: `confidence` (stored per memory, default 1.0) weighs the
hit; `recency` = 1 / (1 + age_days/90) from `created_at`, so stale memories
fade instead of silently dominating. Unknown timestamps are neutral (0.5).
"""

from __future__ import annotations

from datetime import datetime, timezone

from .context import context_for
from .embed import embed_text
from .review import effective_status, visible_statuses

_INDEXES = (("Symbol", "symbol_embedding"), ("Note", "note_embedding"))


def _recency(created_at) -> float:
    if not created_at:
        return 0.5
    try:
        stamp = datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
    except ValueError:
        return 0.5
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    age_days = max(0.0, (datetime.now(timezone.utc) - stamp).total_seconds() / 86400)
    return 1.0 / (1.0 + age_days / 90.0)


def _confidence(value) -> float:
    try:
        return max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return 1.0


def _memory_meta(db) -> dict[str, dict]:
    try:
        rows = db.execute(
            "MATCH (m:Memory) RETURN m.id AS id, m.created_at AS created_at, "
            "m.confidence AS confidence, m.contradicts_with AS contradicts_with, "
            "m.review_status AS review_status"
        )
        return {
            row["id"]: {
                "created_at": row["created_at"],
                "confidence": _confidence(row["confidence"]),
                "contradicts_with": row["contradicts_with"],
                "review_status": effective_status(row),
            }
            for row in rows
        }
    except Exception:
        return {}


def search_memories(db, query: str, limit: int = 10, include_pending: bool = False) -> list[dict]:
    """Vector search over trusted memories (pending only if requested)."""
    limit = max(1, min(int(limit), 50))
    visible = visible_statuses(include_pending)
    rows = list(db.execute(
        "MATCH (m:Memory) "
        "SEARCH m IN (VECTOR INDEX memory_embedding FOR $q LIMIT $k) SCORE AS score "
        "RETURN m.id AS id, m.text AS text, m.created_at AS created_at, "
        "m.confidence AS confidence, m.contradicts_with AS contradicts_with, "
        "m.review_status AS review_status, score AS score "
        "ORDER BY score DESC",
        {"q": embed_text(query), "k": min(200, limit * 4)},
    ))
    out = []
    for row in rows:
        row = dict(row)
        row["review_status"] = effective_status(row)
        if row["review_status"] not in visible:
            continue
        row["confidence"] = _confidence(row.get("confidence"))
        row["recency"] = round(_recency(row.get("created_at")), 4)
        out.append(row)
        if len(out) >= limit:
            break
    return out


def search_documents(db, query: str, limit: int = 10) -> list[dict]:
    """Vector search over Symbol and Note nodes (not just memories)."""
    limit = max(1, min(int(limit), 50))
    hits: list[dict] = []
    vector = embed_text(query)
    for label, index in _INDEXES:
        try:
            rows = list(db.execute(
                f"MATCH (n:{label}) SEARCH n IN (VECTOR INDEX {index} FOR $q LIMIT $k) "
                f"SCORE AS score RETURN n.id AS id, coalesce(n.name, n.title) AS label, "
                f"n.path AS path, score AS score ORDER BY score DESC",
                {"q": vector, "k": limit},
            ))
        except Exception:
            continue  # index absent on a pre-Fase-3 store
        for row in rows:
            hits.append({
                "kind": label, "key": row["id"], "label": row["label"],
                "path": row["path"], "score": row["score"],
            })
    hits.sort(key=lambda r: r["score"] or 0, reverse=True)
    return hits[:limit]


def search_all(db, query: str, limit: int = 10, include_pending: bool = False) -> list[dict]:
    """Semantic search across memories, symbols, and notes in one ranking."""
    memories = [
        {"kind": "Memory", "key": r["id"], "label": r["text"], "text": r["text"],
         "score": r["score"], "created_at": r.get("created_at"), "review_status": r["review_status"],
         "confidence": r["confidence"], "recency": r["recency"],
         "contradicts_with": r.get("contradicts_with")}
        for r in search_memories(db, query, limit, include_pending=include_pending)
    ]
    documents = [
        {**r, "confidence": 1.0, "recency": 1.0}
        for r in search_documents(db, query, limit)
    ]
    merged = memories + documents
    merged.sort(key=lambda r: r["score"] or 0, reverse=True)
    return merged[: max(1, min(int(limit), 50))]


def hybrid_context(
    db,
    key: str,
    query: str = "",
    depth: int = 3,
    limit: int = 40,
    memory_limit: int = 10,
    document_limit: int = 10,
    include_pending: bool = False,
) -> list[dict]:
    """Graph neighbours + vector hits, deduped and reranked by `score`."""
    graph_rows = context_for(db, key, depth, limit)
    meta = _memory_meta(db)
    merged: dict[tuple[str, str], dict] = {}

    def _memory_weight(info: dict) -> float:
        confidence = info.get("confidence", 1.0)
        recency = _recency(info.get("created_at"))
        return (0.7 + 0.3 * confidence) * (0.85 + 0.15 * recency)

    visible = visible_statuses(include_pending)
    for rank, row in enumerate(graph_rows, start=1):
        row = dict(row)
        weight = 1.0
        if row["kind"] == "Memory":
            info = meta.get(row["key"], {})
            if info.get("review_status", "approved") not in visible:
                continue
            row["review_status"] = info.get("review_status", "approved")
            row["confidence"] = info.get("confidence", 1.0)
            row["recency"] = round(_recency(info.get("created_at")), 4)
            if info.get("contradicts_with"):
                row["contradicts_with"] = info["contradicts_with"]
            weight = _memory_weight(info)
        row["score"] = round(61 * weight / (60 + rank), 4)
        merged[(row["kind"], row["key"])] = row

    if query:
        for rank, hit in enumerate(
                search_memories(db, query, memory_limit, include_pending=include_pending), start=1):
            node_key = hit["id"]
            weight = _memory_weight(hit)
            component = 61 * weight / (60 + rank)
            existing = merged.get(("Memory", node_key))
            if existing is None:
                merged[("Memory", node_key)] = {
                    "kind": "Memory", "key": node_key, "label": hit["text"],
                    "distance": 0, "via": ["VECTOR"], "score": round(component, 4),
                    "vector_score": hit["score"], "confidence": hit["confidence"],
                    "review_status": hit.get("review_status", "approved"),
                    "recency": hit["recency"],
                    **({"contradicts_with": hit["contradicts_with"]} if hit.get("contradicts_with") else {}),
                }
            else:
                existing["vector_score"] = hit["score"]
                existing["score"] = round(existing["score"] + component, 4)

        for rank, hit in enumerate(search_documents(db, query, document_limit), start=1):
            component = 61 / (60 + rank)
            map_key = (hit["kind"], hit["key"])
            existing = merged.get(map_key)
            if existing is None:
                merged[map_key] = {
                    "kind": hit["kind"], "key": hit["key"],
                    "label": hit["label"], "path": hit.get("path"),
                    "distance": 0, "via": ["VECTOR"], "score": round(component, 4),
                    "vector_score": hit["score"],
                }
            else:
                existing["vector_score"] = hit["score"]
                existing["score"] = round(existing["score"] + component, 4)

    rows = sorted(
        merged.values(),
        key=lambda r: (-(r["score"] or 0), r["distance"], r["kind"], str(r["label"])),
    )
    return rows[: max(1, min(int(limit), 200))]
