"""Server-side state for hosted (multi-user) Loom.

One JSON document (`server.json` under the server data dir) holds users,
sessions, projects, share tokens, and the audit log. Each project owns a
separate Relate store file, so tenants never share a graph. Passwords are
PBKDF2-HMAC-SHA256 hashed; session/share tokens are stored only as SHA-256
hashes. Writes are serialised with a lock and persisted atomically.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import queue
import secrets
import shutil
import threading
import zipfile
from concurrent.futures import Future
from datetime import datetime, timezone
from pathlib import Path

from .db import connect
from .schema import ensure_schema
from .store import resolve_store as resolve_local_store

STORE_NAME = "loom.rl"
DEMO_PROJECT = "demo"
_PBKDF2_ITERATIONS = 200_000


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _hash_password(password: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _PBKDF2_ITERATIONS).hex()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class _ConnectionProxy:
    """Thread-safe handle: every execute() runs on the state's worker thread.

    Relate connections are thread-affine AND a store file allows only one
    open connection, so a single worker thread owns all connections and
    other threads submit work through a queue.
    """

    def __init__(self, state: "ServerState", project_id: str):
        self._state = state
        self._pid = project_id

    def execute(self, query, params=None):
        return self._state._dispatch(self._pid, "execute", (query, params or {}))

    def close(self):  # owned by ServerState; closing via proxy is a no-op
        return None


class ServerState:
    def __init__(self, data_dir: str | Path, demo_store: str | Path | None = None):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.meta_path = self.data_dir / "server.json"
        self._lock = threading.Lock()
        self._proxies: dict[str, _ConnectionProxy] = {}
        self._conn_locks: dict[str, threading.Lock] = {}
        self._work_q: queue.Queue = queue.Queue()
        self._meta = self._load()
        self._worker = threading.Thread(target=self._worker_loop, daemon=True, name="loom-db-worker")
        self._worker.start()
        demo_path = Path(demo_store) if demo_store else resolve_local_store()
        if DEMO_PROJECT not in self._meta["projects"]:
            self._meta["projects"][DEMO_PROJECT] = {
                "id": DEMO_PROJECT,
                "name": "demo",
                "owner": "local",
                "github_repo": "",
                "gitlab_repo": "",
                "store_path": str(demo_path),
                "members": {"local": "owner"},
                "created_at": _now(),
            }
            self._save()

    # -- persistence -------------------------------------------------------
    def _load(self) -> dict:
        if self.meta_path.is_file():
            data = json.loads(self.meta_path.read_text(encoding="utf-8"))
            data.setdefault("users", {})
            data.setdefault("sessions", {})
            data.setdefault("projects", {})
            data.setdefault("shares", {})
            data.setdefault("audit", [])
            return data
        return {"users": {}, "sessions": {}, "projects": {}, "shares": {}, "audit": []}

    def _save(self) -> None:
        tmp = self.meta_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._meta, indent=2), encoding="utf-8")
        tmp.replace(self.meta_path)

    def audit(self, user: str, action: str, project_id: str = "", detail: str = "") -> None:
        with self._lock:
            self._meta["audit"].append({
                "at": _now(), "user": user, "action": action,
                "project": project_id, "detail": detail,
            })
            self._meta["audit"] = self._meta["audit"][-1000:]
            self._save()

    def audits(self, project_id: str | None = None, limit: int = 100) -> list[dict]:
        rows = self._meta["audit"]
        if project_id:
            rows = [r for r in rows if r["project"] == project_id]
        return list(reversed(rows[-limit:]))

    # -- users & sessions --------------------------------------------------
    def create_user(self, username: str, password: str, role: str = "member") -> dict:
        username = username.strip()
        if not username or len(password) < 8:
            raise ValueError("username required and password must be at least 8 characters")
        with self._lock:
            if username in self._meta["users"]:
                raise ValueError(f"user {username!r} already exists")
            salt = secrets.token_bytes(16)
            self._meta["users"][username] = {
                "salt": salt.hex(),
                "password_hash": _hash_password(password, salt),
                "role": role,
                "created_at": _now(),
            }
            self._save()
        self.audit(username, "user.register")
        return {"username": username, "role": role}

    def bootstrap_admin(self) -> bool:
        """Create the env-configured admin user on first run. Returns True if created."""
        username = os.environ.get("LOOM_ADMIN_USER")
        password = os.environ.get("LOOM_ADMIN_PASSWORD")
        if not username or not password:
            return False
        if username in self._meta["users"]:
            return False
        self.create_user(username, password, role="admin")
        return True

    def is_admin(self, username: str) -> bool:
        user = self._meta["users"].get(username)
        return bool(user and user.get("role") == "admin")

    def login(self, username: str, password: str) -> str:
        user = self._meta["users"].get(username)
        if not user:
            raise ValueError("invalid credentials")
        candidate = _hash_password(password, bytes.fromhex(user["salt"]))
        if not secrets.compare_digest(candidate, user["password_hash"]):
            raise ValueError("invalid credentials")
        token = secrets.token_urlsafe(32)
        expires = datetime.now(timezone.utc).timestamp() + 7 * 86400
        with self._lock:
            self._meta["sessions"][_token_hash(token)] = {
                "user": username, "expires": expires,
            }
            self._save()
        self.audit(username, "user.login")
        return token

    def user_for_token(self, token: str) -> str | None:
        if not token:
            return None
        session = self._meta["sessions"].get(_token_hash(token))
        if not session:
            return None
        if session["expires"] < datetime.now(timezone.utc).timestamp():
            return None
        return session["user"]

    def logout(self, token: str) -> None:
        with self._lock:
            self._meta["sessions"].pop(_token_hash(token), None)
            self._save()

    # -- projects ----------------------------------------------------------
    def _project_store(self, project_id: str) -> Path:
        return self.data_dir / "projects" / project_id / STORE_NAME

    def create_project(self, owner: str, name: str, github_repo: str = "",
                       gitlab_repo: str = "") -> dict:
        quota = int(os.environ.get("LOOM_MAX_PROJECTS_PER_USER", "10"))
        owned = [p for p in self._meta["projects"].values() if p["owner"] == owner]
        if quota and len(owned) >= quota:
            raise PermissionError(f"project quota reached ({quota} per user)")
        project_id = f"{owner}-{secrets.token_hex(4)}"
        project = {
            "id": project_id,
            "name": name.strip() or "unnamed",
            "owner": owner,
            "github_repo": github_repo.strip(),
            "gitlab_repo": gitlab_repo.strip(),
            "store_path": str(self._project_store(project_id)),
            "members": {owner: "owner"},
            "created_at": _now(),
        }
        db, _lock = self.db_for(project_id, create_meta=project)
        ensure_schema(db)
        with self._lock:
            self._meta["projects"][project_id] = project
            self._save()
        self.audit(owner, "project.create", project_id, project["name"])
        return project

    def get_project(self, project_id: str) -> dict | None:
        return self._meta["projects"].get(project_id)

    def list_projects(self, username: str) -> list[dict]:
        return [
            p for p in self._meta["projects"].values()
            if username in p.get("members", {}) or p["owner"] == username or self.is_admin(username)
        ]

    def role_of(self, project_id: str, username: str) -> str | None:
        project = self.get_project(project_id)
        if not project:
            return None
        if self.is_admin(username):
            return "admin"
        return project.get("members", {}).get(username)

    def require_role(self, project_id: str, username: str, *roles: str) -> dict:
        project = self.get_project(project_id)
        if not project:
            raise LookupError(project_id)
        role = self.role_of(project_id, username)
        if role not in roles:
            raise PermissionError(f"role {role!r} cannot do this (needs one of {roles})")
        return project

    def add_member(self, requester: str, project_id: str, username: str, role: str = "member") -> dict:
        project = self.require_role(project_id, requester, "owner", "admin")
        if username not in self._meta["users"]:
            raise LookupError(username)
        if role not in ("member", "admin"):
            raise ValueError("role must be member or admin")
        with self._lock:
            project.setdefault("members", {})[username] = role
            self._save()
        self.audit(requester, "project.member.add", project_id, f"{username}:{role}")
        return project

    def set_github_repo(self, requester: str, project_id: str, repo: str) -> dict:
        project = self.require_role(project_id, requester, "owner", "admin")
        with self._lock:
            project["github_repo"] = repo.strip()
            self._save()
        self.audit(requester, "project.github_repo", project_id, repo.strip())
        return project

    def project_by_github_repo(self, full_name: str) -> dict | None:
        for project in self._meta["projects"].values():
            if project.get("github_repo") == full_name:
                return project
        return None

    def set_gitlab_repo(self, requester: str, project_id: str, repo: str) -> dict:
        project = self.require_role(project_id, requester, "owner", "admin")
        with self._lock:
            project["gitlab_repo"] = repo.strip()
            self._save()
        self.audit(requester, "project.gitlab_repo", project_id, repo.strip())
        return project

    def project_by_gitlab_repo(self, full_name: str) -> dict | None:
        for project in self._meta["projects"].values():
            if project.get("gitlab_repo") == full_name:
                return project
        return None

    # -- per-project connections (single worker thread owns them) ----------
    def _worker_loop(self) -> None:
        conns: dict[str, object] = {}
        while True:
            project_id, op, payload, future = self._work_q.get()
            try:
                if op == "close":
                    db = conns.pop(project_id, None)
                    if db is not None:
                        db.close()
                    future.set_result(None)
                    continue
                db = conns.get(project_id)
                if db is None:
                    project = self._meta["projects"][project_id]
                    store_path = Path(project["store_path"])
                    store_path.parent.mkdir(parents=True, exist_ok=True)
                    db = connect(str(store_path))
                    ensure_schema(db)
                    conns[project_id] = db
                query, params = payload
                future.set_result(list(db.execute(query, params)))
            except Exception as exc:  # surfaced to the caller thread
                future.set_exception(exc)

    def _dispatch(self, project_id: str, op: str, payload):
        future: Future = Future()
        self._work_q.put((project_id, op, payload, future))
        return future.result()

    def db_for(self, project_id: str, create_meta: dict | None = None):
        """Return (connection proxy, lock) for a project store."""
        project = create_meta or self.get_project(project_id)
        if not project:
            raise LookupError(project_id)
        # During create_project the meta row is not saved yet; the worker
        # resolves the store path from _meta, so register it in-memory first
        # (create_project saves right after ensure_schema).
        if create_meta is not None:
            self._meta["projects"].setdefault(project_id, create_meta)
        if project_id not in self._conn_locks:
            self._conn_locks[project_id] = threading.Lock()
        if project_id not in self._proxies:
            self._proxies[project_id] = _ConnectionProxy(self, project_id)
        return self._proxies[project_id], self._conn_locks[project_id]

    def close_project(self, project_id: str) -> None:
        self._proxies.pop(project_id, None)
        self._dispatch(project_id, "close", None)

    # -- share links ---------------------------------------------------------
    def create_share(self, requester: str, project_id: str, days: int = 7) -> dict:
        self.require_role(project_id, requester, "owner", "admin", "member")
        token = secrets.token_urlsafe(24)
        share_id = secrets.token_hex(6)
        expires = datetime.now(timezone.utc).timestamp() + max(1, int(days)) * 86400
        with self._lock:
            self._meta["shares"][share_id] = {
                "id": share_id,
                "project": project_id,
                "token_hash": _token_hash(token),
                "created_by": requester,
                "expires": expires,
                "created_at": _now(),
            }
            self._save()
        self.audit(requester, "share.create", project_id, share_id)
        return {"share_id": share_id, "token": token, "expires_days": days}

    def revoke_share(self, requester: str, project_id: str, share_id: str) -> None:
        self.require_role(project_id, requester, "owner", "admin")
        with self._lock:
            self._meta["shares"].pop(share_id, None)
            self._save()
        self.audit(requester, "share.revoke", project_id, share_id)

    def project_for_share(self, token: str) -> str | None:
        digest = _token_hash(token or "")
        for share in self._meta["shares"].values():
            if secrets.compare_digest(share["token_hash"], digest):
                if share["expires"] < datetime.now(timezone.utc).timestamp():
                    return None
                return share["project"]
        return None

    def list_shares(self, requester: str, project_id: str) -> list[dict]:
        self.require_role(project_id, requester, "owner", "admin")
        return [
            {"id": s["id"], "created_by": s["created_by"], "created_at": s["created_at"],
             "expires": s["expires"]}
            for s in self._meta["shares"].values() if s["project"] == project_id
        ]

    # -- export / import -----------------------------------------------------
    def export_project(self, project_id: str) -> bytes:
        """Zip the project store file (connection closed while copying)."""
        project = self.get_project(project_id)
        if not project:
            raise LookupError(project_id)
        _db, lock = self.db_for(project_id)
        with lock:
            self.close_project(project_id)
            store_path = Path(project["store_path"])
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.write(store_path, STORE_NAME)
            # Reopen so subsequent requests keep working.
            self.db_for(project_id)
        return buffer.getvalue()

    def import_project(self, project_id: str, data: bytes) -> dict:
        """Replace a project store from an export zip (previous kept as .bak)."""
        project = self.get_project(project_id)
        if not project:
            raise LookupError(project_id)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = [n for n in archive.namelist() if Path(n).name == STORE_NAME]
            if not names:
                raise ValueError(f"zip must contain {STORE_NAME}")
            payload = archive.read(names[0])
        _db, lock = self.db_for(project_id)
        with lock:
            self.close_project(project_id)
            store_path = Path(project["store_path"])
            store_path.parent.mkdir(parents=True, exist_ok=True)
            if store_path.is_file():
                shutil.copy2(store_path, store_path.with_suffix(".bak"))
            store_path.write_bytes(payload)
            db, _ = self.db_for(project_id)
            ensure_schema(db)
        return {"project": project_id, "bytes": len(payload)}

    # -- admin ----------------------------------------------------------------
    def admin_stats(self) -> dict:
        return {
            "users": len(self._meta["users"]),
            "projects": len(self._meta["projects"]),
            "project_list": [
                {
                    "id": p["id"], "name": p["name"], "owner": p["owner"],
                    "members": sorted(p.get("members", {})),
                }
                for p in self._meta["projects"].values()
            ],
            "audit_events": len(self._meta["audit"]),
        }
