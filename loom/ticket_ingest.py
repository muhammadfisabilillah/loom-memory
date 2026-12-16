"""Ingest Jira/Linear ticket webhooks as pending memories (Fase 8).

Receiver-side only: Jira and Linear push issue webhooks to
`/api/webhooks/tickets?project=<id>`; this module normalizes their very
different payload shapes (Jira ADF bodies vs Linear plain text) into the
same pending-memory pipeline GitHub/GitLab use — provenance
`capture:jira-ticket` / `capture:linear-ticket`, `source_ref` is the
ticket key/identifier. Polling the Jira/Linear APIs is deliberately not
built in: webhooks are the hosted, opt-in path, and `.txt` exports
already ingest in local mode.
"""

from __future__ import annotations

from .github_ingest import build_event_text, ingest_text


def _adf_text(node) -> str:
    """Flatten Atlassian Document Format to plain text (text nodes only)."""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "".join(_adf_text(item) for item in node)
    if isinstance(node, dict):
        if node.get("type") == "text":
            return str(node.get("text") or "")
        text = "".join(_adf_text(child) for child in node.get("content") or [])
        if node.get("type") in ("paragraph", "heading"):
            text += "\n"
        return text
    return ""


def _rich(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return _adf_text(value).strip()


def _comments(raw) -> list[dict]:
    out = []
    for item in raw or []:
        if isinstance(item, dict):
            body = _rich(item.get("body"))
            if body:
                out.append({"body": body})
    return out


def parse_jira(payload: dict) -> dict | None:
    issue = payload.get("issue") or {}
    if not isinstance(issue, dict) or not issue.get("key"):
        return None
    fields = issue.get("fields") or {}
    return {
        "provider": "jira",
        "identifier": str(issue["key"]),
        "title": str(fields.get("summary") or ""),
        "description": _rich(fields.get("description")),
        "comments": _comments((fields.get("comment") or {}).get("comments")),
    }


def parse_linear(payload: dict) -> dict | None:
    data = payload.get("data") or {}
    if not isinstance(data, dict) or not (data.get("identifier") or data.get("id")):
        return None
    return {
        "provider": "linear",
        "identifier": str(data.get("identifier") or data.get("id")),
        "title": str(data.get("title") or ""),
        "description": _rich(data.get("description")),
        "comments": _comments(data.get("comments")),
    }


def parse_ticket_payload(payload: dict, provider: str | None = None) -> dict | None:
    """Normalize a Jira or Linear webhook payload; None when unrecognized."""
    hint = (provider or "").lower()
    if hint == "jira":
        return parse_jira(payload)
    if hint == "linear":
        return parse_linear(payload)
    parsed = parse_jira(payload)
    if parsed:
        return parsed
    if payload.get("type") == "Issue":
        return parse_linear(payload)
    return None


def ingest_ticket(db, parsed: dict) -> dict:
    """Pending memories from a normalized ticket dict (see parse_*)."""
    text = build_event_text(parsed.get("title"), parsed.get("description"),
                            (), parsed.get("comments") or ())
    return ingest_text(db, text, source=f"{parsed['provider']}-ticket",
                       source_ref=parsed["identifier"])
