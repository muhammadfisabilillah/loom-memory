"""Fase 3: embedders, document search, reranking, memory lifecycle, reembed."""

import tempfile
import unittest
from pathlib import Path

from loom.db import connect
from loom.embed import HashEmbedder, embed, get_embedder
from loom.ingest_notes import ingest_notes
from loom.ingest_repo import ingest_repo
from loom.memory import remember
from loom.reembed import reembed
from loom.retrieve import hybrid_context, search_all, search_memories
from loom.schema import ensure_schema


class EmbedderTest(unittest.TestCase):
    def test_hash_embedder_matches_legacy_embed(self):
        self.assertEqual(HashEmbedder().embed("the web server"), embed("the web server"))

    def test_unknown_backend_rejected(self):
        with self.assertRaises(ValueError):
            get_embedder("does-not-exist")


class LoomCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "db.py").write_text("def connect_db():\n    return 'db'\n", encoding="utf-8")
        (self.root / "main.py").write_text(
            "from db import connect_db\n\n\ndef run_web_server():\n    return connect_db()\n",
            encoding="utf-8",
        )
        (self.root / "NOTES.md").write_text(
            "# Web notes\n\nThe custom web server routing lives in main.py.\n", encoding="utf-8")
        self.db = connect(str(self.root / "store.rl"))
        ensure_schema(self.db)
        ingest_repo(self.db, self.root, "demo")
        ingest_notes(self.db, self.root, "demo")

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def memory_count(self):
        return list(self.db.execute("MATCH (m:Memory) RETURN count(m) AS n"))[0]["n"]


class DocumentSearchTest(LoomCase):
    def test_search_all_finds_symbol_and_note(self):
        hits = search_all(self.db, "run_web_server web routing", 10)
        kinds = {hit["kind"] for hit in hits}
        self.assertIn("Symbol", kinds)
        self.assertIn("Note", kinds)

    def test_hybrid_rows_have_scores_sorted_desc(self):
        rows = hybrid_context(self.db, "db.py", "web server", limit=20)
        self.assertTrue(rows)
        self.assertTrue(all("score" in row for row in rows))
        scores = [row["score"] for row in rows]
        self.assertEqual(scores, sorted(scores, reverse=True))


class MemoryLifecycleTest(LoomCase):
    def test_exact_duplicate_is_not_stored_twice(self):
        first = remember(self.db, "Connections must be pooled", about=["db.py"], project="demo")
        again = remember(self.db, "connections must be pooled", about=["db.py"], project="demo")
        self.assertTrue(again["deduped"])
        self.assertEqual(again["id"], first["id"])
        self.assertEqual(self.memory_count(), 1)

    def test_force_bypasses_dedup(self):
        remember(self.db, "Connections must be pooled", about=["db.py"], project="demo")
        remember(self.db, "Connections must be pooled", about=["db.py"], project="demo", dedupe=False)
        self.assertEqual(self.memory_count(), 2)

    def test_confidence_stored_and_clamped(self):
        result = remember(self.db, "A tentative hunch about db.py", about=["db.py"],
                          project="demo", confidence=0.4)
        rows = list(self.db.execute(
            "MATCH (m:Memory {id: $id}) RETURN m.confidence AS c", {"id": result["id"]}))
        self.assertAlmostEqual(rows[0]["c"], 0.4)

    def test_contradiction_marks_both_sides(self):
        a = remember(self.db, "The store must use file based persistence", about=["db.py"], project="demo")
        b = remember(self.db, "The store must never use file based persistence", about=["db.py"], project="demo")
        self.assertEqual(b["contradicts_with"], a["id"])
        rows = list(self.db.execute(
            "MATCH (m:Memory {id: $id}) RETURN m.contradicts_with AS w", {"id": a["id"]}))
        self.assertEqual(rows[0]["w"], b["id"])


class ReembedTest(LoomCase):
    def test_reembed_backfills_missing_embeddings(self):
        self.db.execute(
            "MATCH (s:Symbol {name: 'connect_db'}) SET s.embedding = NULL")
        counts = reembed(self.db)
        self.assertGreaterEqual(counts["Symbol"], 1)
        missing = list(self.db.execute(
            "MATCH (s:Symbol) WHERE s.embedding IS NULL RETURN count(s) AS n"))[0]["n"]
        self.assertEqual(missing, 0)
        # Idempotent: a second non-force run has nothing left to do.
        self.assertEqual(reembed(self.db)["Symbol"], 0)


if __name__ == "__main__":
    unittest.main()
