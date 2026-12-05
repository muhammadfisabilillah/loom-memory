"""Verify the Konteks graph: counts, idempotency, and context retrieval."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from konteks.context import context_for
from konteks.db import connect
from konteks.ingest_notes import ingest_notes
from konteks.ingest_repo import ingest_repo
from konteks.schema import ensure_schema

ROOT = Path(__file__).resolve().parent.parent
PROJECT = "konteks"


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

    context = context_for(db, "konteks/db.py")
    if not context:
        failures.append("context query returned nothing for konteks/db.py")
    kinds = {row["kind"] for row in context}
    for expected in ("File", "Symbol", "Memory"):
        if expected not in kinds:
            failures.append(f"context for konteks/db.py is missing a {expected}")

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1

    print(f"PASS: {first}")
    print(f"PASS: context for konteks/db.py returned {len(context)} nodes ({', '.join(sorted(kinds))})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
