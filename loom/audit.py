"""Decision audit timeline (Fase 7): every memory event, oldest first.

`loom history` answers "what do we know about X, newest first?". The audit
view answers the compliance question instead: "what was decided about X,
in what order, by what source, and what happened to it afterwards?" —
creation, review transitions, and contradiction flags as one chronological
timeline per file/symbol (or for the whole graph).
"""

from __future__ import annotations

_FIELDS = (
    "m.id AS id, m.text AS text, m.memory_kind AS kind, m.confidence AS confidence, "
    "m.source AS source, m.source_ref AS source_ref, m.created_at AS created_at, "
    "m.review_status AS review_status, m.reviewed_at AS reviewed_at, "
    "m.review_reason AS review_reason, m.contradicts_with AS contradicts_with"
)

_EVENT_ORDER = {"created": 0, "contradiction": 1, "reviewed": 2}


def _about_refs(db, memory_id: str) -> list[str]:
    return sorted({
        r["ref"] for r in db.execute(
            "MATCH (m:Memory {id: $id})-[:ABOUT]->(n) "
            "RETURN coalesce(n.path, n.name, n.title) AS ref",
            {"id": memory_id},
        )
    })


def decision_timeline(db, key: str | None = None, kind: str | None = None,
                      limit: int = 200) -> list[dict]:
    """Chronological (oldest first) memory events, optionally filtered.

    Filters: `key` — memories ABOUT this file/symbol/topic; `kind` —
    memory_kind such as `decision`/`constraint`/`fact` (auto-captured
    memories; manual `loom remember` memories have no kind).
    """
    limit = max(1, min(int(limit), 500))
    try:
        if key:
            rows = list(db.execute(
                "MATCH (m:Memory)-[:ABOUT]->(n) "
                f"WHERE n.path = $key OR n.name = $key OR n.title = $key "
                f"RETURN {_FIELDS} LIMIT $limit",
                {"key": key, "limit": limit},
            ))
        else:
            rows = list(db.execute(
                f"MATCH (m:Memory) RETURN {_FIELDS} LIMIT $limit",
                {"limit": limit},
            ))
    except Exception:
        return []

    events: list[dict] = []
    seen: set[str] = set()
    for row in rows:
        row = dict(row)
        if row["id"] in seen:  # ABOUT fan-out can duplicate a memory row
            continue
        seen.add(row["id"])
        if kind and row.get("kind") != kind:
            continue
        base = {
            "memory_id": row["id"],
            "text": row.get("text"),
            "kind": row.get("kind"),
            "confidence": row.get("confidence"),
            "source": row.get("source"),
            "source_ref": row.get("source_ref"),
            "review_status": row.get("review_status") or "approved",
            "about": _about_refs(db, row["id"]),
        }
        events.append({**base, "at": row.get("created_at"), "event": "created"})
        if row.get("contradicts_with"):
            events.append({
                **base, "at": row.get("created_at"), "event": "contradiction",
                "contradicts_with": row["contradicts_with"],
            })
        if row.get("reviewed_at"):
            events.append({
                **base, "at": row["reviewed_at"], "event": "reviewed",
                "review_reason": row.get("review_reason"),
            })

    events.sort(key=lambda e: (str(e["at"] or ""), _EVENT_ORDER.get(e["event"], 99), e["memory_id"]))
    return events[:limit]
