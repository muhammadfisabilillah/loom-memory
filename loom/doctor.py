"""`loom doctor`: check this machine/project is set up to use Loom.

Every check returns a status (`ok`, `warn`, or `fail`), a detail line, and —
when something is off — the exact command that fixes it. Doctor never writes
to MCP client configs; it only reads them.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import os
import shutil
import site
import sys
import sysconfig
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import __version__
from .mcp_install import SERVER_NAME, known_clients
from .store import resolve_store

MIN_PYTHON = (3, 11)
REQUIRED_MODULES = ("relate", "fastapi", "mcp")
DIST_NAME = "loom-context-graph"
# An unrelated PyPI project also named "loom" (a Fabric/Puppet deployment
# tool) ships its own `loom` console script and top-level `loom` package.
# Both installs cannot coexist in one Python: the foreign script shadows
# this CLI (e.g. `loom --version` fails with "arguments are required:
# command") and the packages overwrite each other's files.
FOREIGN_DIST_NAME = "loom"

_UNSET = object()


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


def _dist_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _package_checks(dist_version=_UNSET, foreign_version=_UNSET, code_version: str | None = None) -> list[Check]:
    """Check the installed distribution matches this code, and that the
    unrelated PyPI package named `loom` is not installed alongside."""
    if dist_version is _UNSET:
        dist_version = _dist_version(DIST_NAME)
    if foreign_version is _UNSET:
        foreign_version = _dist_version(FOREIGN_DIST_NAME)
    code_version = __version__ if code_version is None else code_version

    checks: list[Check] = []
    if dist_version is None:
        checks.append(Check(
            "package", "warn",
            f"{DIST_NAME} is not installed in this Python (running from a source checkout?)",
            fix="pip install loom-context-graph   # or: pip install -e .",
        ))
    elif dist_version != code_version:
        checks.append(Check(
            "package", "warn",
            f"installed {DIST_NAME} {dist_version} != loom {code_version} (stale metadata or mixed install)",
            fix="pip install --force-reinstall loom-context-graph   # or: pip install -e .",
        ))
    else:
        checks.append(Check("package", "ok", f"loom-context-graph {dist_version}"))

    if foreign_version is not None:
        checks.append(Check(
            "name-collision", "fail",
            f"unrelated PyPI package 'loom' {foreign_version} is also installed — it ships its own "
            "'loom' command and top-level 'loom' package, which shadow this CLI",
            fix="pip uninstall loom && pip install --force-reinstall loom-context-graph",
        ))
    return checks


def _version_tuple(version: str) -> tuple[int, ...]:
    """Numeric tuple for simple dotted versions (`0.4.10` > `0.4.2`)."""
    out = []
    for piece in str(version).split("."):
        digits = ""
        for ch in piece:
            if not ch.isdigit():
                break
            digits += ch
        out.append(int(digits) if digits else 0)
    return tuple(out)


def _latest_pypi_version(dist: str = DIST_NAME, timeout: float = 3.0) -> str | None:
    """Latest version on PyPI, or None when unreachable (offline doctor stays quiet)."""
    try:
        with urllib.request.urlopen(f"https://pypi.org/pypi/{dist}/json", timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))["info"]["version"]
    except Exception:
        return None


def _update_check(installed_version: str, latest_version: str | None) -> Check:
    """Opt-in (LOOM_CHECK_UPDATES=1) freshness check against PyPI."""
    if latest_version is None:
        return Check(
            "update", "warn",
            "update check enabled but PyPI could not be reached (offline?)",
            fix="re-run when online, or unset LOOM_CHECK_UPDATES",
        )
    if _version_tuple(latest_version) > _version_tuple(installed_version):
        return Check(
            "update", "warn",
            f"{DIST_NAME} {latest_version} available (installed: {installed_version})",
            fix=f"pip install -U {DIST_NAME}",
        )
    return Check("update", "ok", f"{DIST_NAME} {installed_version} is the latest release")


def _expected_script_dirs() -> set[Path]:
    """Script directories a `loom` installed into *this* Python could live in:
    the environment's scripts dir, the interpreter's own dir (venv), and the
    per-user install dir (`pip install --user`)."""
    dirs = {Path(sysconfig.get_path("scripts")), Path(sys.executable).resolve().parent}
    dirs.add(Path(site.getusersitepackages()).parent / "Scripts")
    dirs.add(Path(site.getuserbase()) / "bin")
    return dirs


def _command_check(command: str | None, expected_dirs=None) -> Check:
    if command is None:
        return Check(
            "loom-command", "warn", "`loom` not on PATH (using `python -m loom` works)",
            fix="pip install loom-context-graph",
        )
    if expected_dirs is None:
        expected_dirs = _expected_script_dirs()
    expected = {os.path.normcase(str(Path(d).resolve())) for d in expected_dirs}
    actual = os.path.normcase(str(Path(command).resolve().parent))
    if actual in expected:
        return Check("loom-command", "ok", command)
    return Check(
        "loom-command", "warn",
        f"`loom` on PATH is {command}, not this environment's script — a different loom install may be shadowing it",
        fix="activate the venv that has loom-context-graph installed, or reinstall: "
            "pip install --force-reinstall loom-context-graph   "
            "# verify with `where loom` (Windows) / `which loom` (POSIX)",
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
    checks = [_python_check(), _dependencies_check(), *_package_checks()]
    if os.environ.get("LOOM_CHECK_UPDATES"):
        checks.append(_update_check(__version__, _latest_pypi_version()))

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
    checks.append(_command_check(shutil.which("loom")))
    return checks


def has_failures(checks: list[Check]) -> bool:
    return any(check.status == "fail" for check in checks)
