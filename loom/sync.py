"""Cloud sync (opt-in): push/pull a local store to/from a hosted project.

The local store stays the source of truth on this machine; push uploads it
to a hosted project (whole-store replace, previous server copy kept as .bak
server-side), pull downloads the hosted store (previous local copy kept as
`<store>.bak`). Stdlib HTTPS only.
"""

from __future__ import annotations

import base64
import io
import json
import os
import shutil
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from .store import STORE_FILE


def _request(method: str, url: str, token: str, body: dict | None = None) -> bytes:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        url, data=data, method=method,
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"{method} {url} failed ({exc.code}): {detail}") from exc


def _store_zip(store_path: Path) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(store_path, STORE_FILE)
    return buffer.getvalue()


def push_store(store_path: str | Path, base_url: str, token: str, project_id: str) -> dict:
    """Upload the local store file to a hosted project (owner/admin)."""
    store_path = Path(store_path)
    if not store_path.is_file():
        raise SystemExit(f"no store at {store_path} — run `loom init`/`loom ingest` first")
    url = base_url.rstrip("/") + f"/api/projects/{project_id}/import"
    payload = {"zip_b64": base64.b64encode(_store_zip(store_path)).decode()}
    return json.loads(_request("POST", url, token, payload))


def pull_store(base_url: str, token: str, project_id: str, store_path: str | Path) -> dict:
    """Download a hosted project's store over the local store file."""
    store_path = Path(store_path)
    url = base_url.rstrip("/") + f"/api/projects/{project_id}/export"
    blob = _request("GET", url, token)
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        names = [n for n in archive.namelist() if Path(n).name == STORE_FILE]
        if not names:
            raise RuntimeError(f"export zip has no {STORE_FILE}")
        payload = archive.read(names[0])
    store_path.parent.mkdir(parents=True, exist_ok=True)
    if store_path.is_file():
        shutil.copy2(store_path, store_path.with_suffix(".bak"))
    store_path.write_bytes(payload)
    return {"project": project_id, "bytes": len(payload), "store": str(store_path)}


def resolve_token(explicit: str | None) -> str:
    token = explicit or os.environ.get("LOOM_TOKEN", "")
    if not token:
        raise SystemExit("no token: pass --token or set LOOM_TOKEN (login via POST /api/auth/login)")
    return token
