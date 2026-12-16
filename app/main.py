"""FastAPI app: graph API, hosted multi-project mode, and the web UI.

Local mode (default): one demo store, no auth — exactly the hackathon demo.
Hosted mode (`LOOM_REQUIRE_AUTH=1`): Bearer-token login, per-project stores
and membership roles, share links, export/import, PR webhooks, admin audit.
State lives in `loom.serverstate.ServerState` (data dir `LOOM_SERVER_DATA`,
default `./.loom-server`); the first admin can be bootstrapped with
`LOOM_ADMIN_USER` / `LOOM_ADMIN_PASSWORD`.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import pathlib
import urllib.request

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from loom.context import context_for
from loom.github_ingest import ingest_gitlab_issue, ingest_gitlab_mr, ingest_issue, ingest_pr
from loom.impact import impact_for
from loom.notify import pending_digest, send_notification
from loom.ticket_ingest import ingest_ticket, parse_ticket_payload
from loom.memory import remember as _remember
from loom.report import graph_report
from loom.retrieve import _memory_meta, search_all, search_memories
from loom.review import list_memories, set_review_status
from loom.schema import ensure_schema
from loom.serverstate import DEMO_PROJECT, ServerState
from loom.status import get_status
from loom.store import resolve_store

ROOT = pathlib.Path(__file__).resolve().parent.parent
UI = ROOT / "ui"
if not (UI / "index.html").is_file():
    # installed package: the build lives inside the loom package
    UI = pathlib.Path(__file__).resolve().parent.parent / "loom" / "_webui"

STORE = resolve_store()
REQUIRE_AUTH = os.environ.get("LOOM_REQUIRE_AUTH", "").lower() in ("1", "true", "yes")
STATE = ServerState(os.environ.get("LOOM_SERVER_DATA") or (pathlib.Path.cwd() / ".loom-server"),
                    demo_store=STORE)
STATE.bootstrap_admin()
# Connections are owned by ServerState's worker thread (Relate connections
# are thread-affine and single-open per store file); the demo store's schema
# is ensured lazily on its first dispatched query.

app = FastAPI(title="Loom", version="0.4.0")


# -- helpers ---------------------------------------------------------------

def _bearer(request: Request) -> str:
    header = request.headers.get("authorization", "")
    return header.removeprefix("Bearer ").strip() if header.lower().startswith("bearer ") else ""


def _current_user(request: Request) -> str:
    if not REQUIRE_AUTH:
        return "local"
    user = STATE.user_for_token(_bearer(request))
    if not user:
        raise HTTPException(401, "authentication required")
    return user


def _resolve_project(request: Request, explicit: str | None = None,
                     write: bool = False) -> tuple[str, str]:
    """Return (project_id, username), enforcing membership in hosted mode."""
    user = _current_user(request)
    project_id = (
        explicit
        or request.headers.get("x-loom-project")
        or request.query_params.get("project")
        or DEMO_PROJECT
    )
    project = STATE.get_project(project_id)
    if not project:
        raise HTTPException(404, f"no project {project_id!r}")
    if REQUIRE_AUTH:
        role = STATE.role_of(project_id, user)
        if not role:
            raise HTTPException(403, "not a member of this project")
        if write and role not in ("owner", "admin", "member"):
            raise HTTPException(403, "read-only role")
    return project_id, user


def _project_db(project_id: str):
    return STATE.db_for(project_id)


def _query(db, lock, cypher: str, params: dict | None = None) -> list[dict]:
    with lock:
        return list(db.execute(cypher, params or {}))


def _guard(exc: Exception) -> HTTPException:
    if isinstance(exc, LookupError):
        return HTTPException(404, str(exc) or "not found")
    if isinstance(exc, PermissionError):
        return HTTPException(403, str(exc))
    return HTTPException(400, str(exc))


GRAPH_QUERY = """
MATCH (a)-[r]->(b)
RETURN coalesce(a.id, a.path, a.title, a.name) AS source,
       labels(a)[0] AS source_kind,
       coalesce(a.title, a.name, a.path, a.text) AS source_label,
       type(r) AS rel,
       coalesce(b.id, b.path, b.title, b.name) AS target,
       labels(b)[0] AS target_kind,
       coalesce(b.title, b.name, b.path, b.text) AS target_label
LIMIT $limit
"""


def _graph_payload(db, lock, limit: int) -> dict:
    rows = _query(db, lock, GRAPH_QUERY, {"limit": limit})
    nodes: dict[str, dict] = {}
    edges: list[dict] = []

    def add(key, kind, label):
        node_id = f"{kind}:{key}"
        if node_id not in nodes:
            text = str(label if label is not None else key)
            nodes[node_id] = {"id": node_id, "key": key, "kind": kind, "label": text[:120]}
        return node_id

    for row in rows:
        source = add(row["source"], row["source_kind"], row["source_label"])
        target = add(row["target"], row["target_kind"], row["target_label"])
        edges.append({"source": source, "target": target, "rel": row["rel"]})
    return {"nodes": list(nodes.values()), "edges": edges}


def _context_payload(db, lock, key: str, depth: int, limit: int) -> list[dict]:
    with lock:
        rows = context_for(db, key, depth, limit)
        meta = _memory_meta(db)
    return [
        r for r in rows
        if r["kind"] != "Memory"
        or meta.get(r["key"], {}).get("review_status", "approved") == "approved"
    ]


# -- auth --------------------------------------------------------------------

class CredentialsRequest(BaseModel):
    username: str
    password: str


@app.post("/api/auth/register")
async def register(payload: CredentialsRequest) -> dict:
    try:
        return STATE.create_user(payload.username, payload.password)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/auth/login")
async def login(payload: CredentialsRequest) -> dict:
    try:
        token = STATE.login(payload.username, payload.password)
    except ValueError as exc:
        raise HTTPException(401, str(exc)) from exc
    return {"token": token, "username": payload.username}


@app.post("/api/auth/logout")
async def logout(request: Request) -> dict:
    STATE.logout(_bearer(request))
    return {"ok": True}


@app.get("/api/auth/me")
async def me(request: Request) -> dict:
    user = _current_user(request)
    return {"username": user, "admin": STATE.is_admin(user), "auth_required": REQUIRE_AUTH}


# -- projects ------------------------------------------------------------------

class ProjectCreateRequest(BaseModel):
    name: str
    github_repo: str = ""
    gitlab_repo: str = ""


class MemberRequest(BaseModel):
    username: str
    role: str = "member"


class ProjectPatchRequest(BaseModel):
    github_repo: str | None = None
    gitlab_repo: str | None = None


@app.post("/api/projects")
async def create_project(request: Request, payload: ProjectCreateRequest) -> dict:
    user = _current_user(request)
    try:
        project = STATE.create_project(user, payload.name, payload.github_repo,
                                       gitlab_repo=payload.gitlab_repo)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    return {"id": project["id"], "name": project["name"], "owner": project["owner"]}


@app.get("/api/projects")
async def list_projects(request: Request) -> list[dict]:
    user = _current_user(request)
    return [
        {"id": p["id"], "name": p["name"], "owner": p["owner"],
         "role": STATE.role_of(p["id"], user), "github_repo": p.get("github_repo", ""),
         "gitlab_repo": p.get("gitlab_repo", "")}
        for p in STATE.list_projects(user)
    ]


@app.post("/api/projects/{project_id}/members")
async def add_member(project_id: str, request: Request, payload: MemberRequest) -> dict:
    user = _current_user(request)
    try:
        project = STATE.add_member(user, project_id, payload.username, payload.role)
    except (LookupError, PermissionError, ValueError) as exc:
        raise _guard(exc) from exc
    return {"id": project["id"], "members": project["members"]}


@app.patch("/api/projects/{project_id}")
async def patch_project(project_id: str, request: Request, payload: ProjectPatchRequest) -> dict:
    user = _current_user(request)
    try:
        project = STATE.get_project(project_id)
        if project is None:
            raise LookupError(project_id)
        STATE.require_role(project_id, user, "owner", "admin")
        if payload.github_repo is not None:
            project = STATE.set_github_repo(user, project_id, payload.github_repo)
        if payload.gitlab_repo is not None:
            project = STATE.set_gitlab_repo(user, project_id, payload.gitlab_repo)
    except (LookupError, PermissionError) as exc:
        raise _guard(exc) from exc
    return {"id": project["id"], "github_repo": project.get("github_repo", ""),
            "gitlab_repo": project.get("gitlab_repo", "")}


@app.get("/api/projects/{project_id}/audit")
async def project_audit(project_id: str, request: Request) -> list[dict]:
    user = _current_user(request)
    try:
        STATE.require_role(project_id, user, "owner", "admin")
    except (LookupError, PermissionError) as exc:
        raise _guard(exc) from exc
    return STATE.audits(project_id)


# -- shares / export / import ---------------------------------------------------

class ShareCreateRequest(BaseModel):
    days: int = 7


class ImportRequest(BaseModel):
    zip_b64: str


@app.post("/api/projects/{project_id}/shares")
async def create_share(project_id: str, request: Request, payload: ShareCreateRequest) -> dict:
    user = _current_user(request)
    try:
        return STATE.create_share(user, project_id, payload.days)
    except (LookupError, PermissionError) as exc:
        raise _guard(exc) from exc


@app.get("/api/projects/{project_id}/shares")
async def list_shares(project_id: str, request: Request) -> list[dict]:
    user = _current_user(request)
    try:
        return STATE.list_shares(user, project_id)
    except (LookupError, PermissionError) as exc:
        raise _guard(exc) from exc


@app.delete("/api/projects/{project_id}/shares/{share_id}")
async def revoke_share(project_id: str, share_id: str, request: Request) -> dict:
    user = _current_user(request)
    try:
        STATE.revoke_share(user, project_id, share_id)
    except (LookupError, PermissionError) as exc:
        raise _guard(exc) from exc
    return {"ok": True}


@app.get("/api/share/{token}/graph")
async def share_graph(token: str, limit: int = Query(800, ge=1, le=5000)) -> dict:
    project_id = STATE.project_for_share(token)
    if not project_id:
        raise HTTPException(404, "invalid or expired share link")
    db, lock = _project_db(project_id)
    return _graph_payload(db, lock, limit)


@app.get("/api/share/{token}/context")
async def share_context(token: str, key: str, depth: int = 3, limit: int = 40) -> list[dict]:
    project_id = STATE.project_for_share(token)
    if not project_id:
        raise HTTPException(404, "invalid or expired share link")
    db, lock = _project_db(project_id)
    return _context_payload(db, lock, key, depth, limit)


@app.get("/api/projects/{project_id}/export")
async def export_project(project_id: str, request: Request) -> Response:
    user = _current_user(request)
    try:
        STATE.require_role(project_id, user, "owner", "admin", "member")
        blob = STATE.export_project(project_id)
    except (LookupError, PermissionError) as exc:
        raise _guard(exc) from exc
    STATE.audit(user, "project.export", project_id)
    return Response(
        blob, media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{project_id}-loom.zip"'},
    )


@app.post("/api/projects/{project_id}/import")
async def import_project(project_id: str, request: Request, payload: ImportRequest) -> dict:
    user = _current_user(request)
    try:
        STATE.require_role(project_id, user, "owner", "admin")
        result = STATE.import_project(project_id, base64.b64decode(payload.zip_b64))
    except (LookupError, PermissionError) as exc:
        raise _guard(exc) from exc
    except Exception as exc:
        raise HTTPException(400, f"invalid import bundle: {exc}") from exc
    STATE.audit(user, "project.import", project_id, str(result.get("bytes", "")))
    return result


# -- graph API (project-scoped) ---------------------------------------------------

@app.get("/api/graph")
async def graph(request: Request, project: str | None = None,
                limit: int = Query(800, ge=1, le=5000)) -> dict:
    project_id, _user = _resolve_project(request, project)
    db, lock = _project_db(project_id)
    return _graph_payload(db, lock, limit)


@app.get("/api/context")
async def context(request: Request, key: str, project: str | None = None,
                  depth: int = 3, limit: int = 40) -> list[dict]:
    project_id, _user = _resolve_project(request, project)
    db, lock = _project_db(project_id)
    return _context_payload(db, lock, key, depth, limit)


@app.get("/api/search")
async def search(request: Request, q: str, project: str | None = None,
                 limit: int = Query(20, ge=1, le=100)) -> list[dict]:
    project_id, _user = _resolve_project(request, project)
    db, lock = _project_db(project_id)
    if not q.strip():
        return []
    return _query(db, lock, """
        MATCH (n)
        WHERE toLower(coalesce(n.path, '')) CONTAINS $q
           OR toLower(coalesce(n.name, '')) CONTAINS $q
           OR toLower(coalesce(n.title, '')) CONTAINS $q
        RETURN labels(n)[0] AS kind,
               coalesce(n.title, n.name, n.path) AS label,
               coalesce(n.id, n.path, n.title, n.name) AS key
        ORDER BY label
        LIMIT $limit
        """, {"q": q.strip().lower(), "limit": limit})


@app.get("/api/stats")
async def stats(request: Request, project: str | None = None) -> list[dict]:
    project_id, _user = _resolve_project(request, project)
    db, lock = _project_db(project_id)
    return _query(db, lock, "MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n ORDER BY label")


@app.get("/api/memories")
async def memories(request: Request, q: str, project: str | None = None,
                   limit: int = Query(10, ge=1, le=50)) -> list[dict]:
    project_id, _user = _resolve_project(request, project)
    db, lock = _project_db(project_id)
    with lock:
        return search_memories(db, q, limit)


@app.get("/api/semantic")
async def semantic(request: Request, q: str, project: str | None = None,
                   limit: int = Query(10, ge=1, le=50), include_pending: bool = False) -> list[dict]:
    project_id, _user = _resolve_project(request, project)
    db, lock = _project_db(project_id)
    if not q.strip():
        return []
    with lock:
        return search_all(db, q, limit, include_pending=include_pending)


@app.get("/api/status")
async def status(request: Request, project: str | None = None) -> dict:
    project_id, _user = _resolve_project(request, project)
    db, lock = _project_db(project_id)
    with lock:
        result = get_status(db, ROOT)
    project = STATE.get_project(project_id)
    return {"store": project["store_path"] if project else str(STORE), "project": project_id, **result}


@app.get("/api/report")
async def report(request: Request, project: str | None = None) -> dict:
    project_id, _user = _resolve_project(request, project)
    db, lock = _project_db(project_id)
    with lock:
        return graph_report(db)


@app.get("/api/health")
@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "loom", "store": str(STORE),
            "auth_required": REQUIRE_AUTH, "default_project": DEMO_PROJECT}


# -- review queue -------------------------------------------------------------------

@app.get("/api/review")
async def review(request: Request, project: str | None = None) -> list[dict]:
    project_id, _user = _resolve_project(request, project)
    db, lock = _project_db(project_id)
    with lock:
        return list_memories(db, "pending")


class ReviewRequest(BaseModel):
    action: str  # "accept" | "reject"


@app.post("/api/review/{memory_id}")
async def review_memory(memory_id: str, request: Request, payload: ReviewRequest,
                        project: str | None = None) -> dict:
    if payload.action not in ("accept", "reject"):
        return {"error": "action must be accept or reject"}
    project_id, user = _resolve_project(request, project, write=True)
    db, lock = _project_db(project_id)
    with lock:
        try:
            result = set_review_status(db, memory_id, "approved" if payload.action == "accept" else "rejected")
        except LookupError:
            return {"error": f"no memory {memory_id!r}"}
    STATE.audit(user, f"review.{payload.action}", project_id, memory_id)
    return result


# -- remember (write, quota + audit) -------------------------------------------------

class RememberRequest(BaseModel):
    text: str
    about: list[str] = []
    project: str | None = "loom"
    confidence: float = 1.0
    force: bool = False


@app.post("/api/remember")
async def remember_memory(request: Request, payload: RememberRequest,
                          project: str | None = None) -> dict:
    if not payload.text.strip():
        return {"error": "text is required"}
    project_id, user = _resolve_project(request, project, write=True)
    db, lock = _project_db(project_id)
    quota = int(os.environ.get("LOOM_MAX_MEMORIES_PER_PROJECT", "0"))
    with lock:
        if quota:
            count = list(db.execute("MATCH (m:Memory) RETURN count(m) AS n"))[0]["n"]
            if count >= quota:
                raise HTTPException(403, f"memory quota reached for this project ({quota})")
        result = _remember(db, payload.text.strip(), payload.about, "ui", payload.project,
                           confidence=payload.confidence, dedupe=not payload.force)
    STATE.audit(user, "memory.remember", project_id, result.get("id", ""))
    return result


# -- GitHub PR webhook ------------------------------------------------------------------

def _verify_github_signature(body: bytes, signature: str) -> bool:
    secret = os.environ.get("LOOM_GITHUB_WEBHOOK_SECRET", "")
    if not secret:
        return os.environ.get("LOOM_WEBHOOK_ALLOW_UNSIGNED", "") == "1"
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature or "")


def pr_comment(db, lock, files: list[str], label: str = "PR") -> str:
    lines = [f"## Loom {label} impact analysis", ""]
    if not files:
        lines.append("No changed files were supplied with this event.")
        return "\n".join(lines)
    for rel in files:
        with lock:
            impact = impact_for(db, rel)
            memories = list(db.execute(
                "MATCH (m:Memory)-[:ABOUT]->(n) WHERE n.path = $p RETURN count(m) AS n",
                {"p": rel},
            ))
        affected = impact["affected"] if impact["found"] else []
        names = ", ".join(f"`{row['path']}`" for row in affected[:5])
        suffix = f": {names}" if names else ""
        lines.append(
            f"- `{rel}` — {len(affected)} dependent file(s) transitively{suffix}, "
            f"{memories[0]['n'] if memories else 0} memor{'y' if memories and memories[0]['n'] == 1 else 'ies'} attached"
        )
    lines += ["", f"_Generated by Loom from the {label}'s changed files. Run `loom context <file> --impact` locally for the full chain._"]
    return "\n".join(lines)


def _fetch_pr_files(payload: dict) -> list[str]:
    direct = payload.get("loom_changed_files")
    if isinstance(direct, list):
        return [str(f) for f in direct]
    files_url = (payload.get("pull_request") or {}).get("files_url")
    token = os.environ.get("LOOM_GITHUB_TOKEN", "")
    if files_url and token:
        request = urllib.request.Request(
            files_url, headers={"Authorization": f"Bearer {token}",
                                "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(request, timeout=20) as response:
            data = json.loads(response.read().decode("utf-8"))
        return [str(item["filename"]) for item in data if item.get("filename")]
    return []


def _github_get_best_effort(url, token) -> object:
    """GET JSON from the GitHub API; None on any failure (discussion is optional)."""
    if not url or not token:
        return None
    try:
        request = urllib.request.Request(
            url, headers={"Authorization": f"Bearer {token}",
                          "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception:
        return None


def _fetch_discussion_bodies(url, token) -> list[dict]:
    data = _github_get_best_effort(url, token)
    if not isinstance(data, list):
        return []
    return [item for item in data
            if isinstance(item, dict) and str(item.get("body") or "").strip()]


@app.post("/api/webhooks/github")
async def github_webhook(request: Request) -> dict:
    body = await request.body()
    if not _verify_github_signature(body, request.headers.get("x-hub-signature-256", "")):
        raise HTTPException(401, "invalid webhook signature")
    event = request.headers.get("x-github-event", "")
    if event not in ("pull_request", "issues"):
        return {"ignored": True}
    payload = json.loads(body or b"{}")
    action = (payload.get("action") or "")
    repo = (payload.get("repository") or {}).get("full_name", "")
    project = STATE.project_by_github_repo(repo)
    if not project:
        raise HTTPException(404, f"no Loom project registered for repo {repo!r}")
    project_id = project["id"]
    db, lock = _project_db(project_id)
    ingest_enabled = os.environ.get("LOOM_GITHUB_INGEST", "1") != "0"
    empty_ingest = {"extracted": 0, "stored": [], "duplicates": 0}

    if event == "issues":
        if action not in ("opened", "reopened", "edited"):
            return {"ignored": True, "action": action}
        ingest_result = empty_ingest
        if ingest_enabled:
            token = os.environ.get("LOOM_GITHUB_TOKEN", "")
            comments = _fetch_discussion_bodies(
                (payload.get("issue") or {}).get("comments_url"), token)
            with lock:
                ingest_result = ingest_issue(db, payload, comments)
            STATE.audit("github-webhook", "issue.ingest", project_id,
                        f"{repo}#{payload.get('issue', {}).get('number', '?')}: "
                        f"stored {len(ingest_result['stored'])} pending")
        notified = send_notification(pending_digest(
            f"{repo}#{payload.get('issue', {}).get('number', '?')}",
            len(ingest_result["stored"]))) if ingest_result["stored"] else False
        return {"project": project_id, "ingest": ingest_result, "notified": notified}

    if action not in ("opened", "reopened", "synchronize"):
        return {"ignored": True, "action": action}
    files = _fetch_pr_files(payload)
    comment = pr_comment(db, lock, files)

    ingest_result = empty_ingest
    if ingest_enabled:
        pr_payload = payload.get("pull_request") or {}
        token = os.environ.get("LOOM_GITHUB_TOKEN", "")
        reviews = _fetch_discussion_bodies(
            (pr_payload.get("url") or "") + "/reviews" if pr_payload.get("url") else None, token)
        comments = _fetch_discussion_bodies(pr_payload.get("issue_url"), token)
        with lock:
            ingest_result = ingest_pr(db, payload, reviews, comments, files)
        STATE.audit("github-webhook", "pr.ingest", project_id,
                    f"{repo}#{pr_payload.get('number', '?')}: "
                    f"stored {len(ingest_result['stored'])} pending")

    posted = False
    token = os.environ.get("LOOM_GITHUB_TOKEN", "")
    pr = payload.get("pull_request") or {}
    if os.environ.get("LOOM_GITHUB_COMMENT", "") == "1" and token and pr.get("issue_url"):
        api_request = urllib.request.Request(
            pr["issue_url"] + "/comments",
            data=json.dumps({"body": comment}).encode("utf-8"), method="POST",
            headers={"Authorization": f"Bearer {token}",
                     "Accept": "application/vnd.github+json",
                     "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(api_request, timeout=20) as response:
                posted = 200 <= response.status < 300
        except Exception:
            posted = False
    notified = send_notification(pending_digest(
        f"{repo}#{pr.get('number', '?')}", len(ingest_result["stored"]))) \
        if ingest_result["stored"] else False
    STATE.audit("github-webhook", "pr.analysis", project_id, f"{repo}#{pr.get('number', '?')}")
    return {"project": project_id, "files": files, "comment": comment,
            "posted": posted, "ingest": ingest_result, "notified": notified}


# -- GitLab MR/issue webhook (parity with GitHub) ----------------------------------------

def _verify_gitlab_token(request: Request) -> bool:
    secret = os.environ.get("LOOM_GITLAB_WEBHOOK_TOKEN", "")
    if not secret:
        return os.environ.get("LOOM_WEBHOOK_ALLOW_UNSIGNED", "") == "1"
    return hmac.compare_digest(request.headers.get("x-gitlab-token", "") or "", secret)


def _gitlab_api_url(path: str) -> str:
    base = os.environ.get("LOOM_GITLAB_URL", "https://gitlab.com/api/v4").rstrip("/")
    return f"{base}/{path}"


def _gitlab_get_best_effort(url, token):
    if not url or not token:
        return None
    try:
        request = urllib.request.Request(url, headers={"PRIVATE-TOKEN": token})
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception:
        return None


def _gitlab_notes(url, token) -> list[dict]:
    data = _gitlab_get_best_effort(url, token)
    if not isinstance(data, list):
        return []
    return [item for item in data
            if isinstance(item, dict) and str(item.get("body") or "").strip()]


def _fetch_gitlab_mr_files(payload: dict, token: str) -> list[str]:
    direct = payload.get("loom_changed_files")
    if isinstance(direct, list):
        return [str(f) for f in direct]
    project_id = (payload.get("project") or {}).get("id")
    iid = (payload.get("object_attributes") or {}).get("iid")
    if project_id is None or iid is None or not token:
        return []
    data = _gitlab_get_best_effort(
        _gitlab_api_url(f"projects/{project_id}/merge_requests/{iid}/changes"), token)
    if not isinstance(data, dict):
        return []
    return [str(c["new_path"]) for c in data.get("changes") or []
            if isinstance(c, dict) and c.get("new_path")]


@app.post("/api/webhooks/gitlab")
async def gitlab_webhook(request: Request) -> dict:
    if not _verify_gitlab_token(request):
        raise HTTPException(401, "invalid webhook token")
    payload = json.loads(await request.body() or b"{}")
    kind = payload.get("object_kind")
    if kind not in ("merge_request", "issue"):
        return {"ignored": True}
    attrs = payload.get("object_attributes") or {}
    action = str(attrs.get("action") or "")
    repo = (payload.get("project") or {}).get("path_with_namespace", "")
    project = STATE.project_by_gitlab_repo(repo)
    if not project:
        raise HTTPException(404, f"no Loom project registered for repo {repo!r}")
    project_id = project["id"]
    db, lock = _project_db(project_id)
    token = os.environ.get("LOOM_GITLAB_TOKEN", "")
    ingest_enabled = os.environ.get("LOOM_GITLAB_INGEST", "1") != "0"
    empty_ingest = {"extracted": 0, "stored": [], "duplicates": 0}
    gl_project_id = (payload.get("project") or {}).get("id")
    iid = attrs.get("iid")

    if kind == "issue":
        if action not in ("open", "reopen", "update"):
            return {"ignored": True, "action": action}
        ingest_result = empty_ingest
        if ingest_enabled:
            notes = _gitlab_notes(
                _gitlab_api_url(f"projects/{gl_project_id}/issues/{iid}/notes")
                if gl_project_id is not None and iid is not None else None, token)
            with lock:
                ingest_result = ingest_gitlab_issue(db, payload, notes)
            STATE.audit("gitlab-webhook", "issue.ingest", project_id,
                        f"{repo}#{iid}: stored {len(ingest_result['stored'])} pending")
        notified = send_notification(pending_digest(
            f"{repo}#{iid}", len(ingest_result["stored"]))) if ingest_result["stored"] else False
        return {"project": project_id, "ingest": ingest_result, "notified": notified}

    if action not in ("open", "reopen", "update"):
        return {"ignored": True, "action": action}
    files = _fetch_gitlab_mr_files(payload, token)
    comment = pr_comment(db, lock, files, label="MR")

    ingest_result = empty_ingest
    if ingest_enabled:
        notes = _gitlab_notes(
            _gitlab_api_url(f"projects/{gl_project_id}/merge_requests/{iid}/notes")
            if gl_project_id is not None and iid is not None else None, token)
        with lock:
            ingest_result = ingest_gitlab_mr(db, payload, notes, files)
        STATE.audit("gitlab-webhook", "mr.ingest", project_id,
                    f"{repo}!{iid}: stored {len(ingest_result['stored'])} pending")

    posted = False
    if os.environ.get("LOOM_GITLAB_COMMENT", "") == "1" and token \
            and gl_project_id is not None and iid is not None:
        api_request = urllib.request.Request(
            _gitlab_api_url(f"projects/{gl_project_id}/merge_requests/{iid}/notes"),
            data=json.dumps({"body": comment}).encode("utf-8"), method="POST",
            headers={"PRIVATE-TOKEN": token, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(api_request, timeout=20) as response:
                posted = 200 <= response.status < 300
        except Exception:
            posted = False
    notified = send_notification(pending_digest(
        f"{repo}!{iid}", len(ingest_result["stored"]))) if ingest_result["stored"] else False
    STATE.audit("gitlab-webhook", "mr.analysis", project_id, f"{repo}!{iid}")
    return {"project": project_id, "files": files, "comment": comment,
            "posted": posted, "ingest": ingest_result, "notified": notified}


# -- ticket webhooks (Jira / Linear) --------------------------------------------------------

def _verify_ticket_token(request: Request) -> bool:
    secret = os.environ.get("LOOM_TICKET_WEBHOOK_TOKEN", "")
    if not secret:
        return os.environ.get("LOOM_WEBHOOK_ALLOW_UNSIGNED", "") == "1"
    return hmac.compare_digest(request.headers.get("x-loom-ticket-token", "") or "", secret)


@app.post("/api/webhooks/tickets")
async def ticket_webhook(request: Request, project: str) -> dict:
    if not _verify_ticket_token(request):
        raise HTTPException(401, "invalid webhook token")
    if STATE.get_project(project) is None:
        raise HTTPException(404, f"no Loom project {project!r}")
    payload = json.loads(await request.body() or b"{}")
    parsed = parse_ticket_payload(payload, request.query_params.get("provider"))
    if parsed is None:
        raise HTTPException(
            400, "unrecognized ticket payload (expected a Jira issue or Linear Issue webhook)")
    db, lock = _project_db(project)
    ingest_result = {"extracted": 0, "stored": [], "duplicates": 0}
    if os.environ.get("LOOM_TICKET_INGEST", "1") != "0":
        with lock:
            ingest_result = ingest_ticket(db, parsed)
    actor = f"{parsed['provider']}-webhook"
    STATE.audit(actor, "ticket.ingest", project,
                f"{parsed['identifier']}: stored {len(ingest_result['stored'])} pending")
    notified = send_notification(pending_digest(
        parsed["identifier"], len(ingest_result["stored"]))) if ingest_result["stored"] else False
    return {"provider": parsed["provider"], "identifier": parsed["identifier"],
            "project": project, "ingest": ingest_result, "notified": notified}


# -- admin --------------------------------------------------------------------------------

def _require_admin(request: Request) -> str:
    user = _current_user(request)
    if REQUIRE_AUTH and not STATE.is_admin(user):
        raise HTTPException(403, "admin role required")
    return user


@app.get("/api/admin/stats")
async def admin_stats(request: Request) -> dict:
    _require_admin(request)
    return STATE.admin_stats()


@app.get("/api/admin/audit")
async def admin_audit(request: Request, limit: int = Query(100, ge=1, le=1000)) -> list[dict]:
    _require_admin(request)
    return STATE.audits(limit=limit)


app.mount("/", StaticFiles(directory=UI, html=True), name="ui")
