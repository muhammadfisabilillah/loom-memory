"""Regression test: Windows editors often save .py files with a UTF-8 BOM.

Ingestion must tolerate it (utf-8-sig) instead of silently skipping the file.
"""

import tempfile
import unittest
from pathlib import Path

from loom.db import connect
from loom.ingest_repo import ingest_repo
from loom.schema import ensure_schema


class BomIngestTest(unittest.TestCase):
    def test_python_file_with_bom_is_parsed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "db.py").write_bytes(b"\xef\xbb\xbfdef connect_db():\n    return 'db'\n")
            (root / "main.py").write_bytes(b"\xef\xbb\xbffrom db import connect_db\n")
            db = connect(str(root / "store.rl"))
            try:
                ensure_schema(db)
                stats = ingest_repo(db, root, "demo")
                counts = {
                    row["label"]: row["n"]
                    for row in db.execute(
                        "MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n ORDER BY label"
                    )
                }
            finally:
                db.close()
        self.assertEqual(stats["symbols"], 1)
        self.assertGreaterEqual(stats["imports"], 1)
        self.assertEqual(counts.get("Symbol"), 1)


if __name__ == "__main__":
    unittest.main()
