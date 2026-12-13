"""Fase 5: capture extraction, review gating, forget/history, git capture, MCP."""

import asyncio
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from loom.capture import capture_commits, capture_text, extract_candidates
from loom.db import connect
from loom.ingest_repo import ingest_repo
from loom.memory import remember
from loom.review import forget_memory, list_memories, memory_history, set_review_status
from loom.retrieve import hybrid_context, search_memories
from loom.schema import ensure_schema


TRANSCRIPT = """
User: We decided to store sessions in loom/db.py because SQLite locking was unsafe.
Assistant: Noted. The web server must never bind to 0.0.0.0 in tests.
User: remember: deploys go through the tag workflow in .github/workflows/publish.yml
Assistant: Let me check the weather today.
"""


class CaptureCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "db.py").write_text("def connect_db():\n    return None\n", encoding="utf-8")
        self.db = connect(str(self.root / "store.rl"))
        ensure_schema(self.db)
        ingest_repo(self.db, self.root, "demo")

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()


class ExtractTest(unittest.TestCase):
    def test_kinds_and_about(self):
        candidates = extract_candidates(TRANSCRIPT, {"loom/db.py", ".github/workflows/publish.yml"})
        by_kind = {c.kind for c in candidates}
        self.assertIn("decision", by_kind)
        self.assertIn("constraint", by_kind)
        self.assertIn("fact", by_kind)
        joined_about = {a for c in candidates for a in c.about}
        self.assertIn("loom/db.py", joined_about)
        # The filler sentence produces nothing.
        self.assertFalse(any("weather" in c.text for c in candidates))


class CaptureReviewTest(CaptureCase):
    def test_capture_pending_hidden_until_accepted(self):
        result = capture_text(self.db, TRANSCRIPT, project="demo")
        self.assertGreaterEqual(len(result["stored"]), 2)
        pending = list_memories(self.db, "pending")
        self.assertEqual(len(pending), len(result["stored"]))

        hits = search_memories(self.db, "SQLite locking unsafe sessions", 10)
        self.assertFalse(any("SQLite" in (h["text"] or "") for h in hits))

        for memory_id in result["stored"]:
            set_review_status(self.db, memory_id, "approved")
        hits = search_memories(self.db, "SQLite locking unsafe sessions", 10)
        self.assertTrue(any("SQLite" in (h["text"] or "") for h in hits))

    def test_recapture_is_deduped(self):
        first = capture_text(self.db, TRANSCRIPT, project="demo")
        second = capture_text(self.db, TRANSCRIPT, project="demo")
        self.assertEqual(second["stored"], [])
        self.assertGreater(second["duplicates"], 0)
        self.assertEqual(len(list_memories(self.db, "pending")), len(first["stored"]))

    def test_rejected_never_surfaces(self):
        result = capture_text(self.db, TRANSCRIPT, project="demo")
        for memory_id in result["stored"]:
            set_review_status(self.db, memory_id, "rejected")
        rows = hybrid_context(self.db, "db.py", "SQLite locking", include_pending=True)
        self.assertFalse(any("SQLite" in str(r.get("label", "")) for r in rows))


class ForgetHistoryTest(CaptureCase):
    def test_forget_hides_but_history_keeps(self):
        created = remember(self.db, "The pool size is capped at eight connections",
                           about=["db.py"], project="demo")
        forget_memory(self.db, created["id"], reason="test")
        hits = search_memories(self.db, "pool size eight connections", 10)
        self.assertFalse(any(h["id"] == created["id"] for h in hits))
        history = memory_history(self.db, "db.py")
        row = next(r for r in history if r["id"] == created["id"])
        self.assertEqual(row["review_status"], "forgotten")


class GitCaptureTest(unittest.TestCase):
    def test_capture_from_commits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)

            def git(*args):
                subprocess.run(
                    ["git", "-c", "user.email=t@example.com", "-c", "user.name=T", *args],
                    cwd=root, check=True, capture_output=True)

            (root / "app.py").write_text("x = 1\n", encoding="utf-8")
            git("add", ".")
            git("commit", "-q", "-m",
                "Decided to cache lookups in app.py because the database is slow")
            db = connect(str(root / "store.rl"))
            try:
                ensure_schema(db)
                ingest_repo(db, root, "demo")
                result = capture_commits(db, root, count=5, project="demo")
                pending = list_memories(db, "pending")
            finally:
                db.close()
        self.assertGreaterEqual(result["extracted"], 1)
        self.assertTrue(any("cache lookups" in p["text"] for p in pending))
        self.assertTrue(any("app.py" in p["about"] for p in pending))


class McpSurfaceTest(CaptureCase):
    def test_resources_prompts_and_tools(self):
        async def run():
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client

            repo = str(Path(__file__).resolve().parent.parent)
            env = {**os.environ, "LOOM_STORE": str(self.root / "store.rl"), "PYTHONPATH": repo}
            params = StdioServerParameters(
                command=sys.executable, args=["-m", "loom", "mcp"], cwd=str(self.root), env=env)
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = {t.name for t in (await session.list_tools()).tools}
                    self.assertTrue({"forget", "history"} <= tools)
                    prompts = {p.name for p in (await session.list_prompts()).prompts}
                    self.assertIn("loom_context", prompts)
                    resources = [str(r.uri) for r in (await session.list_resources()).resources]
                    self.assertIn("loom://project/summary", resources)
                    result = await session.get_prompt("loom_context", {"key": "db.py"})
                    text = "".join(
                        getattr(m.content, "text", "") for m in result.messages)
                    self.assertIn("db.py", text)
                    summary = await session.read_resource("loom://project/summary")
                    self.assertIn("File", summary.contents[0].text)

        # The single-file store allows one open connection at a time: close
        # ours while the MCP subprocess (its own connection) runs.
        self.db.close()
        try:
            asyncio.run(run())
        finally:
            self.db = connect(str(self.root / "store.rl"))


if __name__ == "__main__":
    unittest.main()
