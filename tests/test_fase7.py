"""Fase 7: onboarding ask (cited evidence), decision audit, non-code ingest."""

import asyncio
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path

from loom.audit import decision_timeline
from loom.db import connect
from loom.ingest_notes import ingest_notes
from loom.ingest_repo import ingest_repo
from loom.memory import remember
from loom.onboarding import ask
from loom.review import set_review_status
from loom.schema import ensure_schema


def _minimal_pdf(text: str) -> bytes:
    """Hand-built one-page PDF with `text` as its only content stream."""
    content = f"BT /F1 24 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


class ProjectCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "db.py").write_text("def connect_db():\n    return None\n", encoding="utf-8")
        (self.root / "main.py").write_text(
            "from db import connect_db\n\n\ndef run():\n    return connect_db()\n",
            encoding="utf-8",
        )
        self.db = connect(str(self.root / "store.rl"))
        ensure_schema(self.db)
        ingest_repo(self.db, self.root, "demo")

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()


class AskTest(ProjectCase):
    def setUp(self):
        super().setUp()
        remember(self.db, "db.py connections must be pooled because SQLite locking is unsafe",
                 about=["db.py"], project="demo")

    def test_anchored_question_is_grounded_and_every_item_cited(self):
        result = ask(self.db, "How does main.py use db.py, and why was pooling chosen?")
        self.assertTrue(result["anchors"])
        self.assertTrue(result["grounded"])
        self.assertTrue(result["evidence"])
        for item in result["evidence"]:
            self.assertTrue(item["citations"], f"uncited evidence: {item}")
        joined = " ".join(c for item in result["evidence"] for c in item["citations"])
        self.assertIn("IMPORTS", joined)

    def test_substring_noise_is_not_an_anchor(self):
        # 'me' inside "memakainya" (and 'db' inside 'db.py') must not anchor:
        # only the actually-named file grounds the answer.
        result = ask(self.db, "Apa yang terhubung ke loom/db.py dan siapa yang memakainya?")
        # temp project has plain db.py at root, so the path anchor is db.py
        self.assertEqual(result["anchors"], ["db.py"])

    def test_bare_symbol_needs_a_whole_token(self):
        result = ask(self.db, "What does connect_db do in this codebase?")
        self.assertEqual(result["anchors"], ["connect_db"])

    def test_unanchored_question_says_so_and_cites_vector_only(self):
        result = ask(self.db, "What is the airspeed velocity of an unladen swallow?")
        self.assertEqual(result["anchors"], [])
        self.assertFalse(result["grounded"])
        for item in result["evidence"]:
            self.assertTrue(all(c.startswith("VECTOR") for c in item["citations"]))


class AuditTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.first = remember(self.db, "Decided to pool db.py connections", about=["db.py"],
                              project="demo")
        self.second = remember(self.db, "db.py pool must stay at eight", about=["db.py"],
                               project="demo")
        self.other = remember(self.db, "main.py retries once on startup failure",
                              about=["main.py"], project="demo")
        self.db.execute("MATCH (m:Memory {id: $id}) SET m.created_at = $at, m.memory_kind = 'decision'",
                        {"id": self.first["id"], "at": "2026-01-01T09:00:00+00:00"})
        self.db.execute("MATCH (m:Memory {id: $id}) SET m.created_at = $at, m.memory_kind = 'constraint'",
                        {"id": self.second["id"], "at": "2026-02-01T09:00:00+00:00"})
        set_review_status(self.db, self.second["id"], "approved", reason="audit test")

    def test_timeline_is_chronological_and_scoped(self):
        events = decision_timeline(self.db, key="db.py")
        self.assertTrue(all(e["about"] == ["db.py"] for e in events))
        stamps = [e["at"] for e in events]
        self.assertEqual(stamps, sorted(stamps))
        kinds = [(e["event"], e["memory_id"]) for e in events]
        self.assertIn(("created", self.first["id"]), kinds)
        self.assertIn(("created", self.second["id"]), kinds)
        self.assertIn(("reviewed", self.second["id"]), kinds)
        # Oldest decision first.
        self.assertEqual(events[0]["memory_id"], self.first["id"])

    def test_kind_filter(self):
        events = decision_timeline(self.db, kind="decision")
        self.assertTrue(events)
        self.assertTrue(all(e["kind"] == "decision" for e in events))
        self.assertTrue(all(e["memory_id"] == self.first["id"] for e in events))


class NonCodeIngestTest(ProjectCase):
    def setUp(self):
        super().setUp()
        (self.root / "meeting.txt").write_text(
            "# Weekly sync\n\nDecided the db.py pool must stay at eight connections.\n",
            encoding="utf-8")
        (self.root / "ticket.eml").write_text(
            "Subject: Fix db.py pooling\nFrom: dev@example.com\n\n"
            "The db.py pool leaks connections under load.\n",
            encoding="utf-8")
        (self.root / "spec.pdf").write_bytes(_minimal_pdf("Specification for db.py pooling limits"))

    def _titles(self):
        return {r["t"] for r in self.db.execute("MATCH (n:Note) RETURN n.title AS t")}

    def test_txt_and_eml_become_notes_with_mentions(self):
        stats = ingest_notes(self.db, self.root, "demo")
        self.assertGreaterEqual(stats["notes"], 2)
        titles = self._titles()
        self.assertIn("Weekly sync", titles)
        self.assertIn("Fix db.py pooling", titles)  # .eml Subject becomes the title
        mentions = {
            (r["note"], r["file"]) for r in self.db.execute(
                "MATCH (n:Note)-[:MENTIONS]->(f:File) RETURN n.path AS note, f.path AS file")
        }
        self.assertIn(("meeting.txt", "db.py"), mentions)
        self.assertIn(("ticket.eml", "db.py"), mentions)

    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "pypdf extra not installed")
    def test_pdf_becomes_a_note(self):
        stats = ingest_notes(self.db, self.root, "demo")
        self.assertEqual(stats["skipped"], 0)
        titles = self._titles()
        self.assertTrue(any("Specification for db.py" in (t or "") for t in titles), titles)

    def test_deleted_noncode_note_is_pruned(self):
        ingest_notes(self.db, self.root, "demo")
        (self.root / "meeting.txt").unlink()
        stats = ingest_notes(self.db, self.root, "demo")
        self.assertGreaterEqual(stats["pruned"], 1)
        self.assertNotIn("Weekly sync", self._titles())


class McpAskTest(ProjectCase):
    def test_ask_tool_is_exposed_and_grounded(self):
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
                    self.assertIn("ask", tools)
                    result = await session.call_tool("ask", {"question": "How does main.py use db.py?"})
                    return "".join(getattr(c, "text", "") for c in result.content)

        self.db.close()
        try:
            text = asyncio.run(run())
        finally:
            self.db = connect(str(self.root / "store.rl"))
        import json
        payload = json.loads(text)
        self.assertTrue(payload["grounded"])
        self.assertTrue(all(item["citations"] for item in payload["evidence"]))


if __name__ == "__main__":
    unittest.main()
