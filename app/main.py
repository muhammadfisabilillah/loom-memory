"""FastAPI app: graph API and web UI for Loom."""

from __future__ import annotations

import threading
import pathlib

from fastapi import FastAPI, Query
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from loom.context import context_for
from loom.report import graph_report
from loom.db import connect
from loom.memory import remember as _remember
from loom.retrieve import search_all, search_memories
from loom.review import list_memories, set_review_status
from loom.status import get_status
from loom.store import resolve_store

ROOT = pathlib.Path(__file__).resolve().parent.parent
UI = ROOT / "ui"
if not (UI / "index.html").is_file():
    # installed package: the build lives inside the loom package
    UI = pathlib.Path(__file__).resolve().parent.parent / "loom" / "_webui"

app = FastAPI(title="Loom", version="0.3.0")

_db = connect()
STORE = resolve_store()
_lock = threading.Lock()


def query(cypher: str, params: dict | None = None) -> list[dict]:
    with _lock:
        return list(_db.execute(cypher, params or {}))


GRAPH_QUERY = """
MATCH (a)-[r]->(b)
RETURN coalesce(a.id, a.path, a.title, a.name) AS source,
       labels(a)[0] AS source_kind,
       coalesce(a.title, a.name, a.path, a.text) AS source_label,
       type(r) AS rel,
       coalesce(b.id, b.path, b.title, b.name) AS target,
       labels(b)[0] AS target_kind,
       coalesce(b.title, b.name, b.path, b.text) AS target_label
LIMIT $limit
"""


@app.get("/api/graph")
async def graph(limit: int = Query(800, ge=1, le=5000)) -> dict:
    rows = query(GRAPH_QUERY, {"limit": limit})
    nodes: dict[str, dict] = {}
    edges: list[dict] = []

    def add(key, kind, label):
        node_id = f"{kind}:{key}"
        if node_id not in nodes:
            text = str(label if label is not None else key)
            nodes[node_id] = {"id": node_id, "key": key, "kind": kind, "label": text[:120]}
        return node_id

    for row in rows:
        source = add(row["source"], row["source_kind"], row["source_label"])
        target = add(row["target"], row["target_kind"], row["target_label"])
        edges.append({"source": source, "target": target, "rel": row["rel"]})

    return {"nodes": list(nodes.values()), "edges": edges}


@app.get("/api/context")
async def context(key: str, depth: int = 3, limit: int = 40) -> list[dict]:
    with _lock:
        return context_for(_db, key, depth, limit)


@app.get("/api/search")
async def search(q: str, limit: int = Query(20, ge=1, le=100)) -> list[dict]:
    if not q.strip():
        return []
    return query(
        """
        MATCH (n)
        WHERE toLower(coalesce(n.path, '')) CONTAINS $q
           OR toLower(coalesce(n.name, '')) CONTAINS $q
           OR toLower(coalesce(n.title, '')) CONTAINS $q
        RETURN labels(n)[0] AS kind,
               coalesce(n.title, n.name, n.path) AS label,
               coalesce(n.id, n.path, n.title, n.name) AS key
        ORDER BY label
        LIMIT $limit
        """,
        {"q": q.strip().lower(), "limit": limit},
    )


@app.get("/api/stats")
async def stats() -> list[dict]:
    return query("MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n ORDER BY label")


@app.get("/api/memories")
async def memories(q: str, limit: int = Query(10, ge=1, le=50)) -> list[dict]:
    if not q.strip():
        return []
    with _lock:
        return search_memories(_db, q, limit)


@app.get("/api/review")
async def review() -> list[dict]:
    with _lock:
        return list_memories(_db, "pending")


class ReviewRequest(BaseModel):
    action: str  # "accept" | "reject"


@app.post("/api/review/{memory_id}")
async def review_memory(memory_id: str, payload: ReviewRequest) -> dict:
    if payload.action not in ("accept", "reject"):
        return {"error": "action must be accept or reject"}
    with _lock:
        try:
            return set_review_status(_db, memory_id, "approved" if payload.action == "accept" else "rejected")
        except LookupError:
            return {"error": f"no memory {memory_id!r}"}


@app.get("/api/report")
async def report() -> dict:
    with _lock:
        return graph_report(_db)


@app.get("/api/semantic")
async def semantic(q: str, limit: int = Query(10, ge=1, le=50), include_pending: bool = False) -> list[dict]:
    if not q.strip():
        return []
    with _lock:
        return search_all(_db, q, limit, include_pending=include_pending)


@app.get("/api/status")
async def status() -> dict:
    with _lock:
        result = get_status(_db, ROOT)
    return {"store": str(STORE), **result}


@app.get("/api/health")
@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "loom", "store": str(STORE)}


class RememberRequest(BaseModel):
    text: str
    about: list[str] = []
    project: str | None = "loom"
    confidence: float = 1.0
    force: bool = False


@app.post("/api/remember")
async def remember_memory(payload: RememberRequest) -> dict:
    if not payload.text.strip():
        return {"error": "text is required"}
    with _lock:
        return _remember(_db, payload.text.strip(), payload.about, "ui", payload.project,
                         confidence=payload.confidence, dedupe=not payload.force)


app.mount("/", StaticFiles(directory=UI, html=True), name="ui")
