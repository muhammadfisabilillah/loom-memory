"""Delete File nodes that live under a SKIP_DIRS folder.

Pruning runs after SKIP_DIRS changes: paths like `app/ui/index.html` exist on
disk but should not be part of the graph anymore.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from loom.db import connect
from loom.util import SKIP_DIRS


def main() -> int:
    db = connect()
    rows = list(db.execute("MATCH (f:File) RETURN f.path AS path"))
    skipped = [
        row["path"]
        for row in rows
        if any(part in SKIP_DIRS for part in Path(row["path"]).parts)
    ]
    for path in skipped:
        db.execute("MATCH (f:File {path: $path}) DETACH DELETE f", {"path": path})
    print(f"removed {len(skipped)} File nodes under skipped folders")
    for path in skipped:
        print(f"  - {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
