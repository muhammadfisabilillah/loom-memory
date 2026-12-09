"""Register Loom as an MCP server in coding-agent clients.

Supported clients and their config shape:

- `opencode` (global and per-project): `{"mcp": {"loom": {"type": "local", "command": [...], "environment": {...}}}}`
- `claude`: `{"mcpServers": {"loom": {"command": "...", "args": [...]}}}`
- `cursor`: same shape as `claude`

Every writer reads the existing file first and only adds or replaces the
`loom` entry, so unrelated configuration is preserved.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

SERVER_NAME = "loom"


@dataclass
class Client:
    """A coding-agent client that can load an MCP server from a JSON file."""

    name: str
    path: Path
    root_key: str
    style: str  # "array-command" (opencode) or "string-command" (claude/cursor)


def _home() -> Path:
    return Path.home()


def _appdata() -> Path:
    return Path(os.environ.get("APPDATA", _home() / "AppData" / "Roaming"))


def known_clients(project: Path | None = None) -> list[Client]:
    """Return every client whose config location exists on this machine."""
    home = _home()
    candidates = [
        Client("opencode (global)", home / ".config" / "opencode" / "opencode.json", "mcp", "array-command"),
        Client("claude", _appdata() / "Claude" / "claude_desktop_config.json", "mcpServers", "string-command"),
        Client("cursor", home / ".cursor" / "mcp.json", "mcpServers", "string-command"),
    ]
    if project is not None:
        candidates.insert(
            0,
            Client("opencode (project)", project / "opencode.json", "mcp", "array-command"),
        )
    return [client for client in candidates if client.path.exists() or client.name.endswith("(project)")]


def server_launch(store: Path | None) -> tuple[list[str], dict[str, str]]:
    """Return the command argv and environment that start `loom mcp`."""
    script = Path(sys.executable).parent / ("loom.exe" if os.name == "nt" else "loom")
    if script.exists():
        argv = [str(script), "mcp"]
    else:
        argv = [sys.executable, "-m", "loom", "mcp"]
    env: dict[str, str] = {}
    if store is not None:
        env["LOOM_STORE"] = str(store)
    return argv, env


def _entry(client: Client, argv: list[str], env: dict[str, str]) -> dict:
    if client.style == "array-command":
        entry: dict = {"type": "local", "command": argv, "enabled": True}
        if env:
            entry["environment"] = env
        return entry
    return {"command": argv[0], "args": argv[1:], **({"env": env} if env else {})}


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"{path} is not valid JSON ({exc}); fix it first")
    if not isinstance(data, dict):
        raise SystemExit(f"{path} does not contain a JSON object")
    return data


def install(client: Client, argv: list[str], env: dict[str, str], dry_run: bool = False) -> str:
    """Merge the Loom server entry into one client's config. Returns a summary."""
    data = _read_json(client.path)
    bucket = data.setdefault(client.root_key, {})
    if not isinstance(bucket, dict):
        raise SystemExit(f"{client.path}: '{client.root_key}' is not an object")
    existing = bucket.get(SERVER_NAME)
    bucket[SERVER_NAME] = _entry(client, argv, env)

    if dry_run:
        return f"[dry-run] {client.name}: would write {client.root_key}.{SERVER_NAME} -> {client.path}"

    client.path.parent.mkdir(parents=True, exist_ok=True)
    if client.path.exists():
        shutil.copy2(client.path, client.path.with_suffix(client.path.suffix + ".bak"))
    client.path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    action = "updated" if existing else "added"
    return f"{client.name}: {action} {client.root_key}.{SERVER_NAME} in {client.path}"


def install_all(
    project: Path | None = None,
    dry_run: bool = False,
    store: Path | None = None,
) -> list[str]:
    argv, env = server_launch(store)
    clients = known_clients(project)
    if not clients:
        raise SystemExit(
            "no supported MCP client found. Create one of these first:\n"
            "  - opencode:  ~/.config/opencode/opencode.json\n"
            "  - Claude:    %APPDATA%/Claude/claude_desktop_config.json\n"
            "  - Cursor:    ~/.cursor/mcp.json"
        )
    return [install(client, argv, env, dry_run) for client in clients]
