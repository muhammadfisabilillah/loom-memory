"""`loom doctor`: check this machine/project is set up to use Loom.

Every check returns a status (`ok`, `warn`, or `fail`), a detail line, and —
when something is off — the exact command that fixes it. Doctor never writes
to MCP client configs; it only reads them.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from .mcp_install import SERVER_NAME, known_clients
from .store import resolve_store

MIN_PYTHON = (3, 11)
REQUIRED_MODULES = ("relate", "fastapi", "mcp")


@dataclass(frozen=True)
class Check:
    name: str
    status: str  # "ok" | "warn" | "fail"
    detail: str
    fix: str = ""

    def as_dict(self) -> dict:
        return {"name": self.name, "status": self.status, "detail": self.detail, "fix": self.fix}


def _python_check(version_info: tuple[int, ...] = sys.version_info[:2]) -> Check:
    version = ".".join(str(part) for part in version_info)
    if tuple(version_info) >= MIN_PYTHON:
        return Check("python", "ok", f"Python {version} (>= {MIN_PYTHON[0]}.{MIN_PYTHON[1]} required)")
    return Check(
        "python", "fail", f"Python {version} is too old",
        fix=f"install Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ and re-run: pip install loom-context-graph",
    )


def _dependencies_check(find_spec=importlib.util.find_spec) -> Check:
    missing = [name for name in REQUIRED_MODULES if find_spec(name) is None]
    if missing:
        return Check(
            "dependencies", "fail", f"missing packages: {', '.join(missing)}",
            fix="pip install loom-context-graph   # or: pip install -r requirements.txt",
        )
    return Check("dependencies", "ok", f"present: {', '.join(REQUIRED_MODULES)}")


def _store_checks(db, store_path: Path) -> list[Check]:
    checks = [Check("store", "ok", str(store_path))]
    try:
        rows = list(db.execute("MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n"))
    except Exception as exc:  # unreadable/corrupt store
        return checks + [
            Check("store-readable", "fail", f"cannot query store: {exc}",
                  fix="move the file aside and re-init: loom init")
        ]
    counts = {row["label"]: row["n"] for row in rows}
    files = counts.get("File", 0)
    if files:
        checks.append(Check("graph", "ok", f"{sum(counts.values())} nodes ({files} files)"))
    else:
        checks.append(Check(
            "graph", "warn", "store is empty — no files ingested yet",
            fix="loom ingest . --project <name>   # or: loom setup",
        ))
    return checks


def _mcp_check(project: Path) -> Check:
    clients = known_clients(project)
    if not clients:
        return Check("mcp-clients", "warn", "no supported MCP client config found on this machine")
    registered, missing = [], []
    for client in clients:
        try:
            data = json.loads(client.path.read_text(encoding="utf-8")) if client.path.exists() else {}
        except (OSError, json.JSONDecodeError):
            missing.append(f"{client.name} (unreadable config)")
            continue
        bucket = data.get(client.root_key)
        if isinstance(bucket, dict) and SERVER_NAME in bucket:
            registered.append(client.name)
        elif client.name.endswith("(project)"):
            continue  # project config is optional until `loom install-mcp` runs
        else:
            missing.append(client.name)
    if missing:
        return Check(
            "mcp-clients", "warn",
            f"registered: {', '.join(registered) or 'none'}; not registered: {', '.join(missing)}",
            fix="loom install-mcp",
        )
    return Check("mcp-clients", "ok", f"registered in: {', '.join(registered)}")


def run_checks(store: str | Path | None = None, project: str | Path | None = None) -> list[Check]:
    """Run all doctor checks against the resolved store and project."""
    project_path = Path(project or Path.cwd()).resolve()
    store_path = resolve_store(store, project_path)
    checks = [_python_check(), _dependencies_check()]

    if not store_path.exists():
        checks.append(Check(
            "graph", "warn", f"store does not exist yet: {store_path}",
            fix="loom setup   # creates the store, ingests this project, registers MCP",
        ))
    else:
        try:
            from .db import connect

            db = connect(str(store_path))
            try:
                checks.extend(_store_checks(db, store_path))
            finally:
                db.close()
        except Exception as exc:
            checks.append(Check("store-readable", "fail", f"cannot open store: {exc}",
                                  fix="move the file aside and re-init: loom init"))

    checks.append(_mcp_check(project_path))
    command = shutil.which("loom")
    if command:
        checks.append(Check("loom-command", "ok", command))
    else:
        checks.append(Check(
            "loom-command", "warn", "`loom` not on PATH (using `python -m loom` works)",
            fix="pip install loom-context-graph",
        ))
    return checks


def has_failures(checks: list[Check]) -> bool:
    return any(check.status == "fail" for check in checks)
