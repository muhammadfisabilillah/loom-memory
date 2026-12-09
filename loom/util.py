"""Shared helpers: stable ids, path handling, language detection."""

from __future__ import annotations

import hashlib
from pathlib import Path

SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".loom",
    "_webui",
    "data",
    "dist",
    "dist-electron",
    "out",
    "build",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
}

LANGUAGE_BY_SUFFIX = {
    ".py": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".jsx": "javascript",
    ".rs": "rust",
    ".go": "go",
    ".java": "java",
    ".kt": "kotlin",
    ".swift": "swift",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".hpp": "cpp",
    ".cs": "csharp",
    ".rb": "ruby",
    ".php": "php",
    ".sh": "shell",
    ".ps1": "powershell",
    ".sql": "sql",
    ".html": "html",
    ".css": "css",
    ".json": "json",
    ".toml": "toml",
    ".yaml": "yaml",
    ".yml": "yaml",
}

SOURCE_SUFFIXES = set(LANGUAGE_BY_SUFFIX)


def node_id(label: str, key: str) -> str:
    """Deterministic id for a node, so ingestion can MERGE idempotently."""
    digest = hashlib.sha1(f"{label}:{key}".encode("utf-8")).hexdigest()
    return f"{label.lower()}_{digest[:16]}"


def detect_language(path: Path) -> str:
    return LANGUAGE_BY_SUFFIX.get(path.suffix.lower(), "text")


def iter_source_files(root: Path):
    """Yield source files under root, skipping generated and vendored folders."""
    root = Path(root)
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        if path.suffix.lower() in SOURCE_SUFFIXES:
            yield path


def relative_path(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()
