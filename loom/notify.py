"""Best-effort outbound notifications for hosted mode (Fase 8).

One generic JSON webhook (`LOOM_NOTIFY_WEBHOOK_URL`) — Slack/Discord
incoming webhooks and most chat relays accept `{"text": ...}` directly.
Notifications fire only for hosted webhook ingest results (never in
local CLI use), are strictly best-effort: any failure returns False and
must never fail the caller (the webhook that triggered it already did
its job). There is deliberately no built-in SMTP/IMAP: point the URL at
your own mail relay if you want email.
"""

from __future__ import annotations

import json
import os
import urllib.request


def notify_webhook_url() -> str:
    return os.environ.get("LOOM_NOTIFY_WEBHOOK_URL", "")


def send_notification(text: str, *, url: str | None = None, timeout: float = 5.0) -> bool:
    """POST `{"text": ..., "content": ...}` to the notify webhook. Best-effort."""
    url = url or notify_webhook_url()
    if not url or not text:
        return False
    data = json.dumps({"text": text, "content": text}).encode("utf-8")
    request = urllib.request.Request(
        url, data=data, method="POST",
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return 200 <= response.status < 300
    except Exception:
        return False


def pending_digest(source_ref: str, stored_count: int) -> str:
    return (f"Loom: {stored_count} pending memory candidate(s) captured from "
            f"{source_ref} — review with `loom review` or the web UI "
            f"before agents can use them.")
