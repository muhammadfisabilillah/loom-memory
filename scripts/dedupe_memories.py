"""Remove pre-seed memories left over before scripts/seed_demo.py existed.

Keeps only `memory_demo_*` nodes, so the demo store has no duplicates.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from loom.db import connect


def main() -> int:
    db = connect()
    rows = list(db.execute("MATCH (m:Memory) RETURN m.id AS id, m.text AS text"))
    old = [r for r in rows if not r["id"].startswith("memory_demo_")]
    for row in old:
        db.execute("MATCH (m:Memory {id: $id}) DETACH DELETE m", {"id": row["id"]})
        print(f"  - {row['id']}  {str(row['text'])[:60]}")
    total = list(db.execute("MATCH (m:Memory) RETURN count(m) AS n"))[0]["n"]
    print(f"removed {len(old)} old memories ({total} remain)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
