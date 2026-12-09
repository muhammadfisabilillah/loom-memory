"""Remove File nodes whose path is no longer on disk (stale ingestion).

Run after changing SKIP_DIRS or renaming files, so the graph matches reality.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from loom.db import connect


def main() -> int:
    root = Path(".").resolve()
    db = connect()
    rows = list(db.execute("MATCH (f:File) RETURN f.path AS path"))
    stale = [row["path"] for row in rows if not (root / row["path"]).is_file()]
    for path in stale:
        db.execute(
            "MATCH (f:File {path: $path}) DETACH DELETE f",
            {"path": path},
        )
    print(f"removed {len(stale)} stale File nodes")
    for path in stale:
        print(f"  - {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
