"""Fase 8 tickets: Jira (incl. ADF bodies) and Linear payloads -> pending memories."""

import tempfile
import unittest
from pathlib import Path

from loom.db import connect
from loom.ingest_repo import ingest_repo
from loom.review import list_memories
from loom.schema import ensure_schema
from loom.ticket_ingest import ingest_ticket, parse_ticket_payload


def _adf(text: str) -> dict:
    return {"type": "doc", "version": 1, "content": [
        {"type": "paragraph", "content": [{"type": "text", "text": text}]},
    ]}


class TicketIngestTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "leaf.py").write_text("VALUE = 1\n", encoding="utf-8")
        self.db = connect(str(self.root / "store.rl"))
        ensure_schema(self.db)
        ingest_repo(self.db, self.root, "demo")

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def test_jira_adf_description_ingests(self):
        payload = {
            "webhookEvent": "jira:issue_created",
            "issue": {"key": "DEMO-123", "fields": {
                "summary": "Migrate readers",
                "description": _adf("We decided to migrate leaf.py readers to the new API "
                                    "because the old one is deprecated and slow."),
            }},
        }
        parsed = parse_ticket_payload(payload)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["provider"], "jira")
        result = ingest_ticket(self.db, parsed)
        self.assertGreaterEqual(len(result["stored"]), 1)
        pending = {m["id"]: m for m in list_memories(self.db, "pending")}
        row = pending[result["stored"][0]]
        self.assertEqual(row["source"], "capture:jira-ticket")
        self.assertIn("leaf.py", row["about"])
        refs = {r["ref"] for r in self.db.execute("MATCH (m:Memory) RETURN m.source_ref AS ref")}
        self.assertIn("DEMO-123", refs)

    def test_linear_payload_ingests(self):
        payload = {
            "type": "Issue", "action": "create",
            "data": {"identifier": "ENG-4", "title": "Pool connections",
                     "description": "We decided to pool connections in leaf.py because "
                                    "the database is slow under load."},
        }
        parsed = parse_ticket_payload(payload)
        self.assertEqual(parsed["provider"], "linear")
        result = ingest_ticket(self.db, parsed)
        self.assertGreaterEqual(len(result["stored"]), 1)
        pending = {m["id"]: m for m in list_memories(self.db, "pending")}
        self.assertEqual(pending[result["stored"][0]]["source"], "capture:linear-ticket")

    def test_jira_plain_string_description_and_comments(self):
        payload = {
            "issue": {"key": "DEMO-9", "fields": {
                "summary": "Cache",
                "description": "We decided to cache lookups in leaf.py because "
                               "the database is slow under load.",
                "comment": {"comments": [
                    {"body": "Reviewer: the cache must never grow unbounded because "
                             "memory pressure cascades."}]},
            }},
        }
        result = ingest_ticket(self.db, parse_ticket_payload(payload))
        self.assertGreaterEqual(len(result["stored"]), 1)

    def test_unrecognized_payload_is_none(self):
        self.assertIsNone(parse_ticket_payload({"hello": "world"}))
        self.assertIsNone(parse_ticket_payload({"issue": {"nope": 1}}))


if __name__ == "__main__":
    unittest.main()
