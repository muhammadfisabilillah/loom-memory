"""Create the store, apply the schema, and write/read one node."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from konteks.db import connect
from konteks.schema import ensure_schema


def main() -> None:
    db = connect()
    ensure_schema(db)

    db.execute(
        "MERGE (p:Project {name: $name}) "
        "SET p.created_at = coalesce(p.created_at, $now)",
        {"name": "neo4-hackathon", "now": "2026-12-05T00:00:00Z"},
    )

    rows = list(db.execute("MATCH (p:Project) RETURN p.name AS name ORDER BY name"))
    print("projects:", [row["name"] for row in rows])


if __name__ == "__main__":
    main()
