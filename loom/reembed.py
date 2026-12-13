"""`loom reembed`: (re)compute embeddings with the active embedder.

Backfills rows missing an embedding; `--force` recomputes all of them (use
after switching `LOOM_EMBEDDER`). Idempotent: forcing twice yields the same
vectors for deterministic backends.
"""

from __future__ import annotations

from .embed import embed_text, get_embedder, vector_call

_KINDS = ("Memory", "Symbol", "Note")


def _row_text(label: str, row) -> str:
    if label == "Symbol":
        return " ".join(part or "" for part in (row["name"], row["kind"], row["path"]))
    return row["text"] or ""


def reembed(db, force: bool = False, embedder=None) -> dict:
    embedder = embedder or get_embedder()
    counts: dict[str, int] = {}
    for label in _KINDS:
        where = "" if force else " WHERE m.embedding IS NULL"
        rows = list(db.execute(
            f"MATCH (m:{label}){where} RETURN m.id AS id, m.text AS text, "
            "m.name AS name, m.kind AS kind, m.path AS path"
        ))
        done = 0
        for row in rows:
            text = _row_text(label, row)[:4000]
            vector = embed_text(text, embedder)
            db.execute(
                f"MATCH (m:{label} {{id: $id}}) SET m.embedding = {vector_call(len(vector))}",
                {"id": row["id"], "embedding": vector},
            )
            done += 1
        counts[label] = done
    counts["embedder"] = embedder.name
    return counts
