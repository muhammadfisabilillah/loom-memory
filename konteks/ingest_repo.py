"""Ingest a source repository into the Konteks graph."""

from __future__ import annotations

import argparse
import ast
from pathlib import Path

from .db import connect
from .schema import ensure_schema
from .util import detect_language, iter_source_files, node_id, relative_path


def _module_name(rel_path: str) -> str:
    """konteks/db.py -> konteks.db ; app/main.py -> app.main"""
    path = Path(rel_path)
    parts = list(path.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _collect_python_imports(tree: ast.AST, module: str) -> list[str]:
    """Return dotted module names imported by a Python AST."""
    package = module.split(".")[:-1]
    found: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                keep = max(len(package) - (node.level - 1), 0)
                prefix = ".".join(package[:keep])
                base = ".".join(part for part in (prefix, base) if part)
            if base:
                found.append(base)
                found.extend(f"{base}.{alias.name}" for alias in node.names)
    return found


def _collect_symbols(tree: ast.AST):
    """Return (qualified_name, kind, line) for every function and class."""
    symbols = []

    def walk(node: ast.AST, scope: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                kind = "class" if isinstance(child, ast.ClassDef) else "function"
                qualified = f"{scope}.{child.name}" if scope else child.name
                symbols.append((qualified, kind, child.lineno))
                walk(child, qualified)
            else:
                walk(child, scope)

    walk(tree, "")
    return symbols


def ingest_repo(db, root: str | Path = ".", project_name: str | None = None) -> dict:
    """Build File, Symbol, IMPORTS and DEFINES data for a repository."""
    root = Path(root).resolve()
    project_name = project_name or root.name
    stats = {"files": 0, "symbols": 0, "imports": 0}

    db.execute("MERGE (p:Project {name: $name})", {"name": project_name})

    files: dict[str, Path] = {}
    for path in iter_source_files(root):
        rel = relative_path(path, root)
        files[rel] = path
        db.execute(
            "MATCH (p:Project {name: $project}) "
            "MERGE (f:File {id: $id}) "
            "SET f.path = $path, f.language = $language, f.size = $size "
            "MERGE (p)-[:CONTAINS]->(f)",
            {
                "project": project_name,
                "id": node_id("File", rel),
                "path": rel,
                "language": detect_language(path),
                "size": path.stat().st_size,
            },
        )
        stats["files"] += 1

    modules = {_module_name(rel): rel for rel in files}

    for rel, path in files.items():
        if path.suffix.lower() != ".py":
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue

        for symbol, kind, line in _collect_symbols(tree):
            db.execute(
                "MATCH (f:File {path: $file}) "
                "MERGE (s:Symbol {id: $id}) "
                "SET s.name = $name, s.kind = $kind, s.path = $file, s.line = $line "
                "MERGE (f)-[:DEFINES]->(s)",
                {
                    "file": rel,
                    "id": node_id("Symbol", f"{rel}::{symbol}"),
                    "name": symbol,
                    "kind": kind,
                    "line": line,
                },
            )
            stats["symbols"] += 1

        module = _module_name(rel)
        seen: set[str] = set()
        for imported in _collect_python_imports(tree, module):
            target = modules.get(imported)
            if target is None or target == rel or target in seen:
                continue
            seen.add(target)
            db.execute(
                "MATCH (a:File {path: $src}), (b:File {path: $dst}) "
                "MERGE (a)-[:IMPORTS]->(b)",
                {"src": rel, "dst": target},
            )
            stats["imports"] += 1

    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest a repository into Konteks.")
    parser.add_argument("root", nargs="?", default=".", help="repository root")
    parser.add_argument("--project", default=None, help="project name")
    args = parser.parse_args()

    db = connect()
    ensure_schema(db)
    stats = ingest_repo(db, args.root, args.project)
    print(
        f"ingested {stats['files']} files, {stats['symbols']} symbols, "
        f"{stats['imports']} import edges"
    )


if __name__ == "__main__":
    main()
