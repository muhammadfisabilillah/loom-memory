"""Fase 6 (task 2): hosted API — auth, project isolation, shares, export/import,
GitHub webhook, admin, quotas; plus local demo mode regression."""

import base64
import hashlib
import hmac
import importlib
import itertools
import json
import os
import tempfile
import unittest
import zipfile
from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient

ENV_KEYS = ("LOOM_REQUIRE_AUTH", "LOOM_SERVER_DATA", "LOOM_ADMIN_USER", "LOOM_STORE",
            "LOOM_ADMIN_PASSWORD", "LOOM_GITHUB_WEBHOOK_SECRET", "LOOM_GITLAB_WEBHOOK_TOKEN",
            "LOOM_TICKET_WEBHOOK_TOKEN", "LOOM_MAX_MEMORIES_PER_PROJECT")
_TMP = tempfile.TemporaryDirectory()
_APP = None


def load_app(**env):
    global _APP
    import app.main as main

    if _APP is None:
        _APP = main
    for pid in list(_APP.STATE._meta["projects"]):
        _APP.STATE.close_project(pid)
    for key in ENV_KEYS:
        os.environ.pop(key, None)
    os.environ.update(env)
    _APP = importlib.reload(main)
    return _APP


def setUpModule():
    load_app(
        LOOM_REQUIRE_AUTH="1",
        LOOM_STORE=str(Path(_TMP.name) / "demo-auth.rl"),
        LOOM_SERVER_DATA=str(Path(_TMP.name) / "server"),
        LOOM_ADMIN_USER="admin",
        LOOM_ADMIN_PASSWORD="admin-password-1",
        LOOM_GITHUB_WEBHOOK_SECRET="test-secret",
        LOOM_GITLAB_WEBHOOK_TOKEN="gl-test-token",
        LOOM_TICKET_WEBHOOK_TOKEN="ticket-secret",
    )


def tearDownModule():
    load_app(LOOM_STORE=str(Path(_TMP.name) / "demo-final.rl"),
             LOOM_SERVER_DATA=str(Path(_TMP.name) / "demo-server"))
    _TMP.cleanup()


def auth(token):
    return {"Authorization": f"Bearer {token}"}


_COUNTER = itertools.count(1)


class HostedApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(_APP.app)
        cls.admin = cls.client.post("/api/auth/login", json={
            "username": "admin", "password": "admin-password-1"}).json()["token"]

    def make_user(self, prefix="user"):
        name = f"{prefix}{next(_COUNTER)}"
        password = f"{name}-password-1"
        self.client.post("/api/auth/register", json={"username": name, "password": password})
        token = self.client.post("/api/auth/login", json={
            "username": name, "password": password}).json()["token"]
        return name, token

    def make_project(self):
        """Owner + project + second member; returns (pid, owner_token, member_token, member_name)."""
        owner_name, owner = self.make_user("owner")
        member_name, member = self.make_user("member")
        pid = self.client.post("/api/projects", headers=auth(owner),
                               json={"name": "app"}).json()["id"]
        self.client.post(f"/api/projects/{pid}/members", headers=auth(owner),
                         json={"username": member_name})
        return pid, owner, member

    def test_auth_required_and_login(self):
        self.assertEqual(self.client.get("/api/projects").status_code, 401)
        bad = self.client.post("/api/auth/login", json={"username": "admin", "password": "nope-nope"})
        self.assertEqual(bad.status_code, 401)
        me = self.client.get("/api/auth/me", headers=auth(self.admin))
        self.assertEqual(me.json()["username"], "admin")
        self.assertTrue(me.json()["admin"])

    def test_project_isolation_and_remember_permissions(self):
        pid, alice, _bob = self.make_project()
        outsider_name, outsider = self.make_user("outsider")

        denied = self.client.post("/api/remember?project=" + pid, headers=auth(outsider),
                                  json={"text": "was not invited here", "project": "x"})
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(self.client.get("/api/graph?project=" + pid, headers=auth(outsider)).status_code, 403)

        ok = self.client.post("/api/remember?project=" + pid, headers=auth(_bob),
                              json={"text": "cache lookups in db.py", "about": ["db.py"]})
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(self.client.post("/api/remember?project=" + pid,
                                          json={"text": "anon"}).status_code, 401)
        audit = self.client.get(f"/api/projects/{pid}/audit", headers=auth(alice)).json()
        self.assertTrue(any(a["action"] == "memory.remember" for a in audit))
        self.assertEqual(self.client.get(f"/api/projects/{pid}/audit", headers=auth(outsider)).status_code, 403)

    def test_share_link_readonly_and_revoke(self):
        pid, alice, _member = self.make_project()
        share = self.client.post(f"/api/projects/{pid}/shares", headers=auth(alice),
                                 json={"days": 1}).json()
        self.assertEqual(self.client.get(f"/api/share/{share['token']}/graph").status_code, 200)
        self.client.delete(f"/api/projects/{pid}/shares/{share['share_id']}", headers=auth(alice))
        self.assertEqual(self.client.get(f"/api/share/{share['token']}/graph").status_code, 404)

    def test_export_import_roundtrip(self):
        pid, alice, member = self.make_project()
        self.client.post("/api/remember?project=" + pid, headers=auth(member),
                         json={"text": "a memory worth exporting"})
        exported = self.client.get(f"/api/projects/{pid}/export", headers=auth(alice))
        self.assertEqual(exported.status_code, 200)
        with zipfile.ZipFile(BytesIO(exported.content)) as archive:
            self.assertIn("loom.rl", archive.namelist())

        other = self.client.post("/api/projects", headers=auth(alice),
                                 json={"name": "restored"}).json()
        imported = self.client.post(
            f"/api/projects/{other['id']}/import", headers=auth(alice),
            json={"zip_b64": base64.b64encode(exported.content).decode()})
        self.assertEqual(imported.status_code, 200, imported.text)
        stats = self.client.get(f"/api/stats?project={other['id']}", headers=auth(alice))
        self.assertIn("Memory", {r["label"] for r in stats.json()})

    def test_memory_quota(self):
        pid, alice, member = self.make_project()
        self.client.post("/api/remember?project=" + pid, headers=auth(member),
                         json={"text": "first memory fills the quota"})
        os.environ["LOOM_MAX_MEMORIES_PER_PROJECT"] = "1"
        try:
            response = self.client.post("/api/remember?project=" + pid, headers=auth(alice),
                                        json={"text": "one too many memories here"})
            self.assertEqual(response.status_code, 403)
        finally:
            os.environ.pop("LOOM_MAX_MEMORIES_PER_PROJECT", None)

    def test_github_webhook_pr_impact(self):
        pid, alice, _member = self.make_project()
        self.client.patch(f"/api/projects/{pid}", headers=auth(alice),
                          json={"github_repo": "octo/demo"})
        src = Path(_TMP.name) / "prsrc"
        src.mkdir(exist_ok=True)
        (src / "leaf.py").write_text("VALUE = 1\n", encoding="utf-8")
        (src / "top.py").write_text("from leaf import VALUE\n", encoding="utf-8")
        db, lock = _APP.STATE.db_for(pid)
        from loom.ingest_repo import ingest_repo
        with lock:
            ingest_repo(db, src, "demo")

        payload = {
            "action": "opened",
            "repository": {"full_name": "octo/demo"},
            "pull_request": {"number": 7, "issue_url": "https://api.github.com/x"},
            "loom_changed_files": ["leaf.py"],
        }
        raw = json.dumps(payload).encode()
        signature = "sha256=" + hmac.new(b"test-secret", raw, hashlib.sha256).hexdigest()
        headers = {"X-GitHub-Event": "pull_request", "X-Hub-Signature-256": signature}
        response = self.client.post("/api/webhooks/github", content=raw, headers=headers)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertIn("top.py", body["comment"] or "")
        self.assertFalse(body["posted"])  # dry-run without LOOM_GITHUB_COMMENT=1
        unsigned = self.client.post("/api/webhooks/github", content=raw,
                                    headers={"X-GitHub-Event": "pull_request"})
        self.assertEqual(unsigned.status_code, 401)

    def test_github_webhook_ingests_pr_body_as_pending(self):
        pid, alice, _member = self.make_project()
        self.client.patch(f"/api/projects/{pid}", headers=auth(alice),
                          json={"github_repo": "octo/ingest-demo"})
        src = Path(_TMP.name) / "pingest"
        src.mkdir(exist_ok=True)
        (src / "leaf.py").write_text("VALUE = 1\n", encoding="utf-8")
        db, lock = _APP.STATE.db_for(pid)
        from loom.ingest_repo import ingest_repo
        with lock:
            ingest_repo(db, src, "demo")

        payload = {
            "action": "opened",
            "repository": {"full_name": "octo/ingest-demo"},
            "pull_request": {
                "number": 11, "title": "Pool connections",
                "body": "We decided to pool connections in leaf.py because the "
                        "database is slow under load.",
                "issue_url": "https://api.github.com/x",
            },
            "loom_changed_files": ["leaf.py"],
        }
        raw = json.dumps(payload).encode()
        signature = "sha256=" + hmac.new(b"test-secret", raw, hashlib.sha256).hexdigest()
        headers = {"X-GitHub-Event": "pull_request", "X-Hub-Signature-256": signature}
        os.environ["LOOM_NOTIFY_WEBHOOK_URL"] = "http://127.0.0.1:9/hook"  # dead on purpose
        try:
            response = self.client.post("/api/webhooks/github", content=raw, headers=headers)
        finally:
            os.environ.pop("LOOM_NOTIFY_WEBHOOK_URL", None)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertGreaterEqual(len(response.json()["ingest"]["stored"]), 1)
        # Best-effort: unreachable notify endpoint must not fail the webhook.
        self.assertFalse(response.json()["notified"])

        with lock:
            rows = list(db.execute(
                "MATCH (m:Memory) WHERE m.review_status = 'pending' "
                "RETURN m.source AS source, m.source_ref AS ref"))
        self.assertTrue(any(r["source"] == "capture:github-pr"
                            and r["ref"] == "octo/ingest-demo#11" for r in rows), rows)

        # Redelivery (e.g. synchronize) dedupes instead of storing twice.
        again = self.client.post("/api/webhooks/github", content=raw, headers=headers)
        self.assertEqual(again.json()["ingest"]["stored"], [])

    def test_gitlab_webhook_mr_impact_and_ingest(self):
        pid, alice, _member = self.make_project()
        patched = self.client.patch(f"/api/projects/{pid}", headers=auth(alice),
                                    json={"gitlab_repo": "group/gl-demo"})
        self.assertEqual(patched.status_code, 200, patched.text)
        self.assertEqual(patched.json()["gitlab_repo"], "group/gl-demo")
        src = Path(_TMP.name) / "glsrc"
        src.mkdir(exist_ok=True)
        (src / "leaf.py").write_text("VALUE = 1\n", encoding="utf-8")
        (src / "top.py").write_text("from leaf import VALUE\n", encoding="utf-8")
        db, lock = _APP.STATE.db_for(pid)
        from loom.ingest_repo import ingest_repo
        with lock:
            ingest_repo(db, src, "demo")

        payload = {
            "object_kind": "merge_request",
            "project": {"id": 42, "path_with_namespace": "group/gl-demo"},
            "object_attributes": {
                "iid": 5, "action": "open", "title": "Pool connections",
                "description": "We decided to pool connections in leaf.py because "
                               "the database is slow under load.",
            },
            "loom_changed_files": ["leaf.py"],
        }
        raw = json.dumps(payload).encode()
        headers = {"X-Gitlab-Token": "gl-test-token"}
        response = self.client.post("/api/webhooks/gitlab", content=raw, headers=headers)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertIn("top.py", body["comment"] or "")
        self.assertIn("MR impact", body["comment"] or "")
        self.assertFalse(body["posted"])  # dry-run without LOOM_GITLAB_COMMENT=1
        self.assertGreaterEqual(len(body["ingest"]["stored"]), 1)

        with lock:
            rows = list(db.execute(
                "MATCH (m:Memory) WHERE m.review_status = 'pending' "
                "RETURN m.source AS source, m.source_ref AS ref"))
        self.assertTrue(any(r["source"] == "capture:gitlab-mr"
                            and r["ref"] == "group/gl-demo!5" for r in rows), rows)

        unsigned = self.client.post("/api/webhooks/gitlab", content=raw,
                                    headers={"X-Gitlab-Token": "wrong"})
        self.assertEqual(unsigned.status_code, 401)

    def test_ticket_webhook_jira_ingest(self):
        pid, alice, _member = self.make_project()
        src = Path(_TMP.name) / "ticketsrc"
        src.mkdir(exist_ok=True)
        (src / "leaf.py").write_text("VALUE = 1\n", encoding="utf-8")
        db, lock = _APP.STATE.db_for(pid)
        from loom.ingest_repo import ingest_repo
        with lock:
            ingest_repo(db, src, "demo")

        payload = {
            "webhookEvent": "jira:issue_created",
            "issue": {"key": "DEMO-9", "fields": {
                "summary": "Pool connections",
                "description": "We decided to pool connections in leaf.py because "
                               "the database is slow under load.",
            }},
        }
        headers = {"X-Loom-Ticket-Token": "ticket-secret"}
        response = self.client.post(f"/api/webhooks/tickets?project={pid}",
                                    headers=headers, json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["provider"], "jira")
        self.assertEqual(body["identifier"], "DEMO-9")
        self.assertGreaterEqual(len(body["ingest"]["stored"]), 1)
        with lock:
            rows = list(db.execute(
                "MATCH (m:Memory) WHERE m.review_status = 'pending' "
                "RETURN m.source AS source, m.source_ref AS ref"))
        self.assertTrue(any(r["source"] == "capture:jira-ticket" and r["ref"] == "DEMO-9"
                            for r in rows), rows)

        bad_token = self.client.post(f"/api/webhooks/tickets?project={pid}",
                                     headers={"X-Loom-Ticket-Token": "wrong"}, json=payload)
        self.assertEqual(bad_token.status_code, 401)
        unknown = self.client.post(f"/api/webhooks/tickets?project={pid}",
                                   headers=headers, json={"hello": "world"})
        self.assertEqual(unknown.status_code, 400)

    def test_admin_endpoints_require_admin(self):
        _name, token = self.make_user("carol")
        self.assertEqual(self.client.get("/api/admin/stats", headers=auth(token)).status_code, 403)
        stats = self.client.get("/api/admin/stats", headers=auth(self.admin))
        self.assertEqual(stats.status_code, 200)
        self.assertGreaterEqual(stats.json()["users"], 2)


class LocalDemoModeTest(unittest.TestCase):
    def test_no_auth_local_mode_still_works(self):
        main = load_app(LOOM_STORE=str(Path(_TMP.name) / "demo-local.rl"),
                        LOOM_SERVER_DATA=str(Path(_TMP.name) / "local-server"))
        client = TestClient(main.app)
        graph = client.get("/api/graph?limit=5")
        self.assertEqual(graph.status_code, 200)
        self.assertIn("nodes", graph.json())
        health = client.get("/health").json()
        self.assertFalse(health["auth_required"])


if __name__ == "__main__":
    unittest.main()
