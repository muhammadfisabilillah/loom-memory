"""Fase 8: GitHub PR/issue text ingests as pending, provenance-tagged memories."""

import tempfile
import unittest
from pathlib import Path

from loom.db import connect
from loom.github_ingest import ingest_gitlab_issue, ingest_gitlab_mr, ingest_issue, ingest_pr
from loom.ingest_repo import ingest_repo
from loom.review import list_memories
from loom.schema import ensure_schema


def _pr_payload(body: str, number: int = 7, title: str = "Pool connections") -> dict:
    return {
        "repository": {"full_name": "octo/demo"},
        "pull_request": {"number": number, "title": title, "body": body},
    }


class GithubIngestTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "leaf.py").write_text("VALUE = 1\n", encoding="utf-8")
        (self.root / "top.py").write_text("from leaf import VALUE\n", encoding="utf-8")
        self.db = connect(str(self.root / "store.rl"))
        ensure_schema(self.db)
        ingest_repo(self.db, self.root, "demo")

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def test_pr_body_decisions_become_pending_with_provenance(self):
        result = ingest_pr(self.db, _pr_payload(
            "We decided to pool connections in leaf.py because the database "
            "is slow under load. The pool must never exceed eight connections."),
            files=["leaf.py"])
        self.assertGreaterEqual(len(result["stored"]), 1)
        pending = {m["id"]: m for m in list_memories(self.db, "pending")}
        for memory_id in result["stored"]:
            self.assertIn(memory_id, pending)
            self.assertEqual(pending[memory_id]["source"], "capture:github-pr")
        refs = {r["ref"] for r in self.db.execute(
            "MATCH (m:Memory) RETURN m.source_ref AS ref")}
        self.assertIn("octo/demo#7", refs)

    def test_path_mention_links_about_directly(self):
        result = ingest_pr(self.db, _pr_payload(
            "We decided to pool connections in leaf.py because the database is slow."),
            files=["top.py"])
        pending = {m["id"]: m for m in list_memories(self.db, "pending")}
        self.assertIn("leaf.py", pending[result["stored"][0]]["about"])

    def test_no_path_mention_falls_back_to_changed_files(self):
        result = ingest_pr(self.db, _pr_payload(
            "We decided to cache lookups because the database is slow under load."),
            files=["leaf.py"])
        pending = {m["id"]: m for m in list_memories(self.db, "pending")}
        self.assertEqual(pending[result["stored"][0]]["about"], ["leaf.py"])

    def test_review_comments_are_ingested_too(self):
        result = ingest_pr(
            self.db, _pr_payload("Minor tidy-up.", number=9),
            reviews=[{"body": "The pool must never block the request thread "
                               "because timeouts cascade under load."}],
            files=["leaf.py"])
        self.assertGreaterEqual(len(result["stored"]), 1)

    def test_redelivery_is_deduped(self):
        payload = _pr_payload(
            "We decided to cache lookups because the database is slow under load.")
        first = ingest_pr(self.db, payload, files=["leaf.py"])
        second = ingest_pr(self.db, payload, files=["leaf.py"])
        self.assertGreaterEqual(len(first["stored"]), 1)
        self.assertEqual(second["stored"], [])
        self.assertGreaterEqual(second["duplicates"], 1)

    def test_issue_payload_ingests_as_github_issue(self):
        payload = {
            "repository": {"full_name": "octo/demo"},
            "issue": {"number": 3, "title": "Migrate readers",
                      "body": "We decided to migrate leaf.py readers to the new API "
                              "because the old one is deprecated and slow."},
        }
        result = ingest_issue(self.db, payload)
        self.assertGreaterEqual(len(result["stored"]), 1)
        pending = {m["id"]: m for m in list_memories(self.db, "pending")}
        row = pending[result["stored"][0]]
        self.assertEqual(row["source"], "capture:github-issue")
        self.assertIn("leaf.py", row["about"])

    def test_gitlab_mr_ingests_as_pending_with_bang_ref(self):
        payload = {
            "project": {"path_with_namespace": "group/demo"},
            "object_attributes": {
                "iid": 5, "title": "Pool connections",
                "description": "We decided to pool connections in leaf.py because "
                               "the database is slow under load.",
            },
        }
        result = ingest_gitlab_mr(self.db, payload, files=["leaf.py"])
        self.assertGreaterEqual(len(result["stored"]), 1)
        pending = {m["id"]: m for m in list_memories(self.db, "pending")}
        row = pending[result["stored"][0]]
        self.assertEqual(row["source"], "capture:gitlab-mr")
        self.assertIn("leaf.py", row["about"])
        refs = {r["ref"] for r in self.db.execute("MATCH (m:Memory) RETURN m.source_ref AS ref")}
        self.assertIn("group/demo!5", refs)

    def test_gitlab_issue_ingests_with_hash_ref(self):
        payload = {
            "project": {"path_with_namespace": "group/demo"},
            "object_attributes": {
                "iid": 3, "title": "Migrate readers",
                "description": "We decided to migrate leaf.py readers to the new API "
                               "because the old one is deprecated and slow.",
            },
        }
        result = ingest_gitlab_issue(self.db, payload)
        self.assertGreaterEqual(len(result["stored"]), 1)
        pending = {m["id"]: m for m in list_memories(self.db, "pending")}
        self.assertEqual(pending[result["stored"][0]]["source"], "capture:gitlab-issue")

    def test_empty_event_is_a_noop(self):
        result = ingest_pr(self.db, {"repository": {}, "pull_request": {"number": 1}})
        self.assertEqual(result, {"extracted": 0, "stored": [], "duplicates": 0})


if __name__ == "__main__":
    unittest.main()
