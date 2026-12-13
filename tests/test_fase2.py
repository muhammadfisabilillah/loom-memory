"""Fase 2: pruning, stale edges, rename migration, watcher diff, status, hooks."""

import tempfile
import unittest
from pathlib import Path

from loom.db import connect
from loom.hooks import install_hooks
from loom.ingest_notes import ingest_notes
from loom.ingest_repo import ingest_repo
from loom.memory import remember
from loom.schema import ensure_schema
from loom.status import get_status
from loom.watch import diff_snapshots


class ProjectCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "db.py").write_text("def connect_db():\n    return 'db'\n", encoding="utf-8")
        (self.root / "main.py").write_text(
            "from db import connect_db\n\n\ndef run():\n    return connect_db()\n",
            encoding="utf-8",
        )
        (self.root / "NOTES.md").write_text(
            "# Notes\n\nThe store lives in db.py.\n", encoding="utf-8")
        self.db = connect(str(self.root / "store.rl"))
        ensure_schema(self.db)
        ingest_repo(self.db, self.root, "demo")
        ingest_notes(self.db, self.root, "demo")

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def paths(self):
        return {r["path"] for r in self.db.execute("MATCH (f:File) RETURN f.path AS path")}

    def symbol_names(self):
        return {r["name"] for r in self.db.execute("MATCH (s:Symbol) RETURN s.name AS name")}


class PruneTest(ProjectCase):
    def test_deleted_file_is_pruned_with_its_symbol(self):
        (self.root / "db.py").unlink()
        stats = ingest_repo(self.db, self.root, "demo")
        self.assertEqual(stats["pruned"], 1)
        self.assertNotIn("db.py", self.paths())
        self.assertNotIn("connect_db", self.symbol_names())

    def test_stale_symbol_and_import_removed_on_edit(self):
        (self.root / "main.py").write_text("def other():\n    return 1\n", encoding="utf-8")
        ingest_repo(self.db, self.root, "demo")
        self.assertNotIn("run", self.symbol_names())
        self.assertIn("other", self.symbol_names())
        imports = list(self.db.execute(
            "MATCH (a:File {path: 'main.py'})-[:IMPORTS]->(b:File) RETURN b.path AS path"))
        self.assertEqual(imports, [])

    def test_deleted_note_is_pruned(self):
        (self.root / "NOTES.md").unlink()
        stats = ingest_notes(self.db, self.root, "demo")
        self.assertEqual(stats["pruned"], 1)
        titles = [r["t"] for r in self.db.execute("MATCH (n:Note) RETURN n.title AS t")]
        self.assertEqual(titles, [])


class RenameTest(ProjectCase):
    def test_rename_migrates_memory_and_note_edges(self):
        remember(self.db, "db connection must be pooled", about=["db.py"], project="demo")
        (self.root / "db.py").rename(self.root / "store.py")
        (self.root / "main.py").write_text(
            "from store import connect_db\n", encoding="utf-8")
        (self.root / "NOTES.md").write_text(
            "# Notes\n\nThe store lives in store.py.\n", encoding="utf-8")
        ingest_repo(self.db, self.root, "demo")
        ingest_notes(self.db, self.root, "demo")

        self.assertNotIn("db.py", self.paths())
        self.assertIn("store.py", self.paths())
        about = list(self.db.execute(
            "MATCH (m:Memory)-[:ABOUT]->(f:File) RETURN f.path AS path"))
        self.assertIn("store.py", [r["path"] for r in about])
        mentions = list(self.db.execute(
            "MATCH (n:Note)-[:MENTIONS]->(f:File) RETURN f.path AS path"))
        self.assertIn("store.py", [r["path"] for r in mentions])


class WatchDiffTest(unittest.TestCase):
    def test_diff(self):
        old = {"a.py": (1, 10), "b.py": (1, 5), "c.md": (1, 3)}
        new = {"a.py": (2, 10), "c.md": (1, 3), "d.py": (1, 7)}
        changed, deleted = diff_snapshots(old, new)
        self.assertEqual(changed, {"a.py", "d.py"})
        self.assertEqual(deleted, {"b.py"})


class StatusTest(ProjectCase):
    def test_pending_changes_after_edit_without_ingest(self):
        status = get_status(self.db, self.root, "demo")
        self.assertEqual(status["pending_total"], 0)
        self.assertIsNotNone(status["last_ingest_at"])

        (self.root / "main.py").write_text("x = 1\n", encoding="utf-8")
        (self.root / "extra.py").write_text("y = 2\n", encoding="utf-8")
        (self.root / "db.py").unlink()
        status = get_status(self.db, self.root, "demo")
        self.assertEqual(status["pending"]["modified"], ["main.py"])
        self.assertEqual(status["pending"]["new"], ["extra.py"])
        self.assertEqual(status["pending"]["deleted"], ["db.py"])


class HooksTest(unittest.TestCase):
    def test_install_hooks_idempotent_and_preserves_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hooks = root / ".git" / "hooks"
            hooks.mkdir(parents=True)
            (hooks / "post-commit").write_text("#!/bin/sh\necho existing\n", encoding="utf-8")
            install_hooks(root, "demo")
            install_hooks(root, "demo")
            text = (hooks / "post-commit").read_text(encoding="utf-8")
            self.assertIn("echo existing", text)
            self.assertEqual(text.count("# --- loom ---"), 2)  # open + end marker
            self.assertTrue((hooks / "post-checkout").exists())


if __name__ == "__main__":
    unittest.main()
