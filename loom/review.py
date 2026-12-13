"""Review queue, forget, and history for memories.

Status lifecycle lives on the Memory node (`review_status`):
- missing/`approved` — trusted, visible to retrieval (all pre-Fase-5 memories)
- `pending`           — auto-captured, awaiting a human decision
- `rejected`          — reviewed and dismissed (kept for the record)
- `forgotten`         — user asked to forget (kept, append-only history)

Retrieval checks this status: pending/rejected/forgotten never surface
unless explicitly requested, and rejected/forgotten never surface at all.
"""

from __future__ import annotations

from datetime import datetime, timezone

_APPROVED = "approved"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def effective_status(row) -> str:
    return row.get("review_status") or _APPROVED


def visible_statuses(include_pending: bool = False) -> tuple[str, ...]:
    return (_APPROVED, "pending") if include_pending else (_APPROVED,)


def list_memories(db, status: str = "pending", limit: int = 50) -> list[dict]:
    """Memories with a given review_status (missing status counts approved)."""
    if status == _APPROVED:
        where = "WHERE coalesce(m.review_status, 'approved') = 'approved'"
    else:
        where = "WHERE m.review_status = $status"
    rows = list(db.execute(
        f"MATCH (m:Memory) {where} RETURN m.id AS id, m.text AS text, "
        "m.confidence AS confidence, m.memory_kind AS kind, m.source AS source, "
        "m.created_at AS created_at, m.contradicts_with AS contradicts_with "
        "ORDER BY m.created_at DESC LIMIT $limit",
        {"status": status, "limit": max(1, min(int(limit), 200))},
    ))
    out = []
    for row in rows:
        about = sorted({
            r["ref"] for r in db.execute(
                "MATCH (m:Memory {id: $id})-[:ABOUT]->(n) "
                "RETURN coalesce(n.path, n.name, n.title) AS ref",
                {"id": row["id"]},
            )
        })
        out.append({**dict(row), "about": about, "review_status": status})
    return out


def set_review_status(db, memory_id: str, status: str, reason: str = "") -> dict:
    """Transition one memory; returns the updated row or raises LookupError."""
    rows = list(db.execute(
        "MATCH (m:Memory {id: $id}) RETURN m.id AS id, m.review_status AS review_status",
        {"id": memory_id},
    ))
    if not rows:
        raise LookupError(memory_id)
    params = {"id": memory_id, "status": status, "at": _now(), "reason": reason}
    db.execute(
        "MATCH (m:Memory {id: $id}) SET m.review_status = $status, "
        "m.reviewed_at = $at, m.review_reason = $reason",
        params,
    )
    return {"id": memory_id, "review_status": status, "reviewed_at": params["at"]}


def forget_memory(db, memory_id: str, reason: str = "") -> dict:
    """Append-only forget: the node stays, retrieval stops seeing it."""
    return set_review_status(db, memory_id, "forgotten", reason)


def memory_history(db, key: str | None = None, limit: int = 50) -> list[dict]:
    """All memories (any status), newest first, optionally about one target."""
    if key:
        rows = list(db.execute(
            "MATCH (m:Memory)-[:ABOUT]->(n) "
            "WHERE n.path = $key OR n.name = $key OR n.title = $key "
            "RETURN m.id AS id, m.text AS text, m.review_status AS review_status, "
            "m.confidence AS confidence, m.memory_kind AS kind, m.source AS source, "
            "m.created_at AS created_at, m.contradicts_with AS contradicts_with, "
            "m.reviewed_at AS reviewed_at ORDER BY m.created_at DESC LIMIT $limit",
            {"key": key, "limit": max(1, min(int(limit), 200))},
        ))
    else:
        rows = list(db.execute(
            "MATCH (m:Memory) RETURN m.id AS id, m.text AS text, "
            "m.review_status AS review_status, m.confidence AS confidence, "
            "m.memory_kind AS kind, m.source AS source, m.created_at AS created_at, "
            "m.contradicts_with AS contradicts_with, m.reviewed_at AS reviewed_at "
            "ORDER BY m.created_at DESC LIMIT $limit",
            {"limit": max(1, min(int(limit), 200))},
        ))
    out = []
    seen_ids: set[str] = set()
    for row in rows:
        if row["id"] in seen_ids:  # ABOUT fan-out can duplicate a memory row
            continue
        seen_ids.add(row["id"])
        item = {**dict(row), "review_status": effective_status(row)}
        out.append(item)
    return out
