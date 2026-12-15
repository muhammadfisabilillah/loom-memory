"""Ingest GitHub/GitLab PR/issue text as pending memories (Fase 8).

The Fase 6 webhook already analyzes a PR's changed files; this module
also harvests what the PR *says* — title, body, review comments, issue
comments — through the existing capture pipeline. Extracted candidates
land as `pending` memories (source `capture:github-pr` /
`capture:github-issue`, `source_ref` like `octo/demo#7`) and stay
invisible to retrieval until a human accepts them via `loom review`.

Candidates that mention a known file link ABOUT it directly; candidates
with no file mention fall back to the PR's changed files (only ones
already in the graph), so the memory still anchors to the code it
shipped with. Re-delivery (synchronize, edited) dedupes via capture.
"""

from __future__ import annotations

from .capture import capture_text
from .memory import _link_about


def _body(item: dict) -> str:
    return str((item or {}).get("body") or "").strip()


def build_event_text(title: str | None, body: str | None,
                     reviews=(), comments=()) -> str:
    """Title + body + review/comment bodies as one capture text."""
    parts: list[str] = []
    if title and str(title).strip():
        parts.append(str(title).strip())
    if body and str(body).strip():
        parts.append(str(body).strip())
    for item in list(reviews) + list(comments):
        text = _body(item)
        if text:
            parts.append(text)
    return "\n".join(parts)


def ingest_text(db, text: str, *, source: str, source_ref: str, files=()) -> dict:
    """Capture pending memories from `text`; tag provenance; anchor to files."""
    if not text.strip():
        return {"extracted": 0, "stored": [], "duplicates": 0}
    result = capture_text(db, text, source=source)
    if result["stored"]:
        known = {r["path"] for r in db.execute("MATCH (f:File) RETURN f.path AS path")}
        targets = [f for f in files if f in known]
        for memory_id in result["stored"]:
            db.execute("MATCH (m:Memory {id: $id}) SET m.source_ref = $ref",
                       {"id": memory_id, "ref": source_ref})
            if targets:
                has_about = list(db.execute(
                    "MATCH (m:Memory {id: $id})-[:ABOUT]->() RETURN count(*) AS n",
                    {"id": memory_id}))[0]["n"]
                if not has_about:
                    for path in targets:
                        _link_about(db, memory_id, path)
    return result


def ingest_pr(db, payload: dict, reviews=(), comments=(), files=()) -> dict:
    """Pending memories from a pull_request webhook payload + fetched discussion."""
    pr = payload.get("pull_request") or {}
    repo = (payload.get("repository") or {}).get("full_name", "")
    text = build_event_text(pr.get("title"), pr.get("body"), reviews, comments)
    return ingest_text(db, text, source="github-pr",
                       source_ref=f"{repo}#{pr.get('number', '?')}", files=files)


def _gitlab_ref(payload: dict, marker: str) -> str:
    repo = (payload.get("project") or {}).get("path_with_namespace", "")
    iid = (payload.get("object_attributes") or {}).get("iid", "?")
    return f"{repo}{marker}{iid}"


def ingest_gitlab_mr(db, payload: dict, notes=(), files=()) -> dict:
    """Pending memories from a GitLab merge_request webhook payload + notes."""
    attrs = payload.get("object_attributes") or {}
    text = build_event_text(attrs.get("title"), attrs.get("description"), (), notes)
    return ingest_text(db, text, source="gitlab-mr",
                       source_ref=_gitlab_ref(payload, "!"), files=files)


def ingest_gitlab_issue(db, payload: dict, notes=()) -> dict:
    """Pending memories from a GitLab issue webhook payload + notes."""
    attrs = payload.get("object_attributes") or {}
    text = build_event_text(attrs.get("title"), attrs.get("description"), (), notes)
    return ingest_text(db, text, source="gitlab-issue",
                       source_ref=_gitlab_ref(payload, "#"))


def ingest_issue(db, payload: dict, comments=()) -> dict:
    """Pending memories from an issues webhook payload + fetched comments."""
    issue = payload.get("issue") or {}
    repo = (payload.get("repository") or {}).get("full_name", "")
    text = build_event_text(issue.get("title"), issue.get("body"), (), comments)
    return ingest_text(db, text, source="github-issue",
                       source_ref=f"{repo}#{issue.get('number', '?')}")
