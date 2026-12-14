"""Fase 6 (task 3): loom push/pull against a live hosted server subprocess."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

from loom.db import connect
from loom.ingest_repo import ingest_repo
from loom.schema import ensure_schema
from loom.sync import pull_store, push_store


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _http(method, url, token=None, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json",
                 **({"Authorization": f"Bearer {token}"} if token else {})})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode())


class SyncLiveTest(unittest.TestCase):
    def test_push_pull_roundtrip_against_live_server(self):
        tmp = Path(tempfile.mkdtemp())
        port = _free_port()
        base = f"http://127.0.0.1:{port}"
        repo = str(Path(__file__).resolve().parent.parent)
        env = {
            **os.environ,
            "PYTHONPATH": repo,
            "LOOM_REQUIRE_AUTH": "1",
            "LOOM_SERVER_DATA": str(tmp / "server"),
            "LOOM_STORE": str(tmp / "demo.rl"),
            "LOOM_ADMIN_USER": "admin",
            "LOOM_ADMIN_PASSWORD": "admin-password-1",
        }
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)],
            cwd=repo, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.time() + 30
            while time.time() < deadline:
                try:
                    _http("GET", base + "/health")
                    break
                except Exception:
                    time.sleep(0.5)
            else:
                self.fail("server did not start")

            # Local store with content, connection closed before push reads it.
            src = tmp / "proj"
            src.mkdir()
            (src / "mod.py").write_text("def synced():\n    return 1\n", encoding="utf-8")
            local_store = tmp / "local.rl"
            db = connect(str(local_store))
            ensure_schema(db)
            ingest_repo(db, src, "demo")
            db.close()

            token = _http("POST", base + "/api/auth/login",
                          body={"username": "admin", "password": "admin-password-1"})["token"]
            project_id = _http("POST", base + "/api/projects", token,
                               {"name": "sync-target"})["id"]

            pushed = push_store(local_store, base, token, project_id)
            self.assertEqual(pushed["project"], project_id)
            stats = _http("GET", f"{base}/api/stats?project={project_id}", token)
            self.assertIn("File", {r["label"] for r in stats})

            pulled_path = tmp / "pulled.rl"
            pulled = pull_store(base, token, project_id, pulled_path)
            self.assertEqual(pulled["bytes"], local_store.stat().st_size)
            db2 = connect(str(pulled_path))
            try:
                files = {r["path"] for r in db2.execute("MATCH (f:File) RETURN f.path AS path")}
            finally:
                db2.close()
            self.assertIn("mod.py", files)
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()


if __name__ == "__main__":
    unittest.main()
