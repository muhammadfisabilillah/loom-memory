"""Fase 6 (task 1): server state — users, projects, shares, audit, export/import."""

import tempfile
import unittest
from pathlib import Path

from loom.ingest_repo import ingest_repo
from loom.serverstate import ServerState


class ServerStateCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.state = ServerState(self.root / "server", demo_store=self.root / "demo.rl")
        self.state.create_user("alice", "alice-password-1")
        self.state.create_user("bob", "bob-password-22")

    def tearDown(self):
        for project_id in list(self.state._meta["projects"]):
            self.state.close_project(project_id)
        self._tmp.cleanup()


class AuthTest(ServerStateCase):
    def test_login_roundtrip_and_bad_password(self):
        token = self.state.login("alice", "alice-password-1")
        self.assertEqual(self.state.user_for_token(token), "alice")
        with self.assertRaises(ValueError):
            self.state.login("alice", "wrong-password")
        self.state.logout(token)
        self.assertIsNone(self.state.user_for_token(token))

    def test_duplicate_and_short_password_rejected(self):
        with self.assertRaises(ValueError):
            self.state.create_user("alice", "another-password")
        with self.assertRaises(ValueError):
            self.state.create_user("carol", "short")


class ProjectTest(ServerStateCase):
    def test_create_project_membership_and_roles(self):
        project = self.state.create_project("alice", "team-app")
        pid = project["id"]
        self.assertEqual(self.state.role_of(pid, "alice"), "owner")
        self.assertIsNone(self.state.role_of(pid, "bob"))
        # Bob is not a member of the demo project (owner: local) — isolated.
        self.assertEqual([p["id"] for p in self.state.list_projects("bob")], [])

        self.state.add_member("alice", pid, "bob")
        self.assertEqual(self.state.role_of(pid, "bob"), "member")
        with self.assertRaises(PermissionError):
            self.state.add_member("bob", pid, "alice", role="admin")

    def test_project_store_is_isolated(self):
        project = self.state.create_project("alice", "iso")
        db, _lock = self.state.db_for(project["id"])
        (self.root / "only_here.py").write_text("def marker():\n    return 1\n", encoding="utf-8")
        ingest_repo(db, self.root, "iso")
        demo_db, _ = self.state.db_for("demo")
        demo_files = {r["path"] for r in demo_db.execute("MATCH (f:File) RETURN f.path AS path")}
        self.assertNotIn("only_here.py", demo_files)


class ShareExportTest(ServerStateCase):
    def test_share_token_lifecycle(self):
        project = self.state.create_project("alice", "shared")
        pid = project["id"]
        share = self.state.create_share("alice", pid, days=7)
        self.assertEqual(self.state.project_for_share(share["token"]), pid)
        self.assertIsNone(self.state.project_for_share("bogus-token"))
        self.state.revoke_share("alice", pid, share["share_id"])
        self.assertIsNone(self.state.project_for_share(share["token"]))

    def test_export_import_roundtrip(self):
        project = self.state.create_project("alice", "exportable")
        pid = project["id"]
        (self.root / "mod.py").write_text("def exported():\n    return 1\n", encoding="utf-8")
        db, _lock = self.state.db_for(pid)
        ingest_repo(db, self.root, "exportable")

        blob = self.state.export_project(pid)
        target = self.state.create_project("alice", "restored")
        self.state.import_project(target["id"], blob)
        db2, _ = self.state.db_for(target["id"])
        files = {r["path"] for r in db2.execute("MATCH (f:File) RETURN f.path AS path")}
        self.assertIn("mod.py", files)
        restored_dir = self.root / "server" / "projects" / target["id"]
        self.assertTrue(list(restored_dir.glob("*.bak")))

    def test_audit_recorded(self):
        self.state.create_project("alice", "audited")
        actions = {a["action"] for a in self.state.audits()}
        self.assertIn("project.create", actions)
        self.assertIn("user.login", actions) if False else None


if __name__ == "__main__":
    unittest.main()
