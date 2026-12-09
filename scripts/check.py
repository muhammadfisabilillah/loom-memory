"""Verify the Loom graph: counts, idempotency, and context retrieval."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from loom.context import context_for
from loom.db import connect
from loom.embed import DIM, embed
from loom.ingest_notes import ingest_notes
from loom.ingest_repo import _collect_js_imports, _collect_js_symbols, ingest_repo
from loom.memory import backfill_embeddings
from loom.retrieve import hybrid_context, search_memories
from loom.schema import ensure_schema

ROOT = Path(__file__).resolve().parent.parent
PROJECT = "loom"


def counts(db) -> dict:
    rows = db.execute(
        "MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n ORDER BY label"
    )
    return {row["label"]: row["n"] for row in rows}


def main() -> int:
    db = connect()
    ensure_schema(db)

    ingest_repo(db, ROOT, PROJECT)
    ingest_notes(db, ROOT, PROJECT)
    first = counts(db)

    ingest_repo(db, ROOT, PROJECT)
    ingest_notes(db, ROOT, PROJECT)
    second = counts(db)

    failures = []
    if first != second:
        failures.append(f"ingestion is not idempotent: {first} != {second}")
    if first.get("File", 0) == 0:
        failures.append("no File nodes were ingested")

    context = context_for(db, "loom/db.py")
    if not context:
        failures.append("context query returned nothing for loom/db.py")
    kinds = {row["kind"] for row in context}
    for expected in ("File", "Symbol", "Memory"):
        if expected not in kinds:
            failures.append(f"context for loom/db.py is missing a {expected}")

    backfill_embeddings(db)
    vector = embed("the web server")
    if len(vector) != DIM:
        failures.append(f"embed() returned {len(vector)} dimensions, expected {DIM}")
    if abs(sum(component * component for component in vector) - 1.0) > 1e-6:
        failures.append("embed() output is not L2-normalised")
    if embed("same text") != embed("same text"):
        failures.append("embed() is not deterministic")
    missing = list(
        db.execute("MATCH (m:Memory) WHERE m.embedding IS NULL RETURN count(m) AS n")
    )[0]["n"]
    if missing:
        failures.append(f"{missing} memories are missing an embedding")

    js_source = (
        'import React from "react";\n'
        'import { helper } from "./helper";\n'
        "const load = () => import('./lazy');\n"
        "export default function App() { return null; }\n"
        "class Foo {}\n"
        "const Bar = () => 1;\n"
    )
    js_specs = _collect_js_imports(js_source)
    for expected in ("react", "./helper", "./lazy"):
        if expected not in js_specs:
            failures.append(f"JS import parser missed {expected!r} (got {js_specs})")
    js_symbols = dict(_collect_js_symbols(js_source))
    for name, kind in (("App", "function"), ("Foo", "class"), ("Bar", "function")):
        if js_symbols.get(name) != kind:
            failures.append(f"JS symbol parser missed {name!r} as {kind}")

    hits = search_memories(db, "where is the web server defined", 3)
    if not hits:
        failures.append("vector search returned no memories")
    hybrid = hybrid_context(db, "loom/db.py", "where is the web server defined", limit=10)
    if not any(row.get("via") == ["VECTOR"] for row in hybrid):
        failures.append("hybrid context returned no vector-ranked memory")

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1

    print(f"PASS: {first}")
    print(f"PASS: context for loom/db.py returned {len(context)} nodes ({', '.join(sorted(kinds))})")
    if hits:
        print(f"PASS: vector search top hit {hits[0]['score']:.4f} - {str(hits[0]['text'])[:60]}")
    print(f"PASS: hybrid context returned {len(hybrid)} nodes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
