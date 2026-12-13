"""Ingest a source repository into the Loom graph."""

from __future__ import annotations

import argparse
import ast
import re
from pathlib import Path

from .db import connect
from .schema import ensure_schema
from .util import detect_language, iter_source_files, node_id, relative_path

# JS/TS: import ... from "spec" | import "spec" | export ... from "spec"
_JS_IMPORT = re.compile(
    r"""(?:^|\n)\s*(?:import\b[^;'"]*?from\s*|import\s*|export\b[^;'"]*?from\s*)(['"])([^'"]+)\1""",
    re.MULTILINE,
)
# require("spec")
_JS_REQUIRE = re.compile(r"""require\(\s*(['"])([^'"]+)\1\s*\)""")
_JS_DYNAMIC_IMPORT = re.compile(r"""import\(\s*(['"])([^'"]+)\1\s*\)""")
# function foo( | const foo = ( | class Foo
_JS_FUNCTION = re.compile(
    r"""^(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)""",
    re.MULTILINE,
)
_JS_ARROW = re.compile(
    r"""^(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\(""",
    re.MULTILINE,
)
_JS_CLASS = re.compile(
    r"""^(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+([A-Za-z_$][\w$]*)""",
    re.MULTILINE,
)
JS_SUFFIXES = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"}
TS_RESOLVE = ["", ".ts", ".tsx", ".js", ".jsx", ".d.ts", "/index.ts", "/index.tsx", "/index.js", "/index.jsx"]


def _module_name(rel_path: str) -> str:
    """loom/db.py -> loom.db ; app/main.py -> app.main"""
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


def _collect_js_imports(text: str) -> list[str]:
    """Return module specifiers imported/required by a JS/TS source file."""
    specs = [m.group(2) for m in _JS_IMPORT.finditer(text)]
    specs.extend(m.group(2) for m in _JS_REQUIRE.finditer(text))
    specs.extend(m.group(2) for m in _JS_DYNAMIC_IMPORT.finditer(text))
    return specs


def _collect_js_symbols(text: str) -> list[tuple[str, str]]:
    """Return (name, kind) for top-level-ish functions, arrows, and classes."""
    symbols: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(name: str, kind: str) -> None:
        if name not in seen:
            seen.add(name)
            symbols.append((name, kind))

    for match in _JS_FUNCTION.finditer(text):
        add(match.group(1), "function")
    for match in _JS_ARROW.finditer(text):
        add(match.group(1), "function")
    for match in _JS_CLASS.finditer(text):
        add(match.group(1), "class")
    return symbols


def _resolve_js_spec(spec: str, rel_path: str, modules: dict[str, str]) -> str | None:
    """Map a JS/TS import specifier to a File path in this repo, if any."""
    if not spec.startswith("."):
        return None  # bare package name (react, lodash): not a repo file
    base = (Path(rel_path).parent / spec).as_posix()
    for suffix in TS_RESOLVE:
        candidate = base + suffix
        if candidate in modules:
            return candidate
    # "./x" may also point at "./x.ts" style paths already normalised
    for file_rel in modules.values():
        stem = file_rel.rsplit(".", 1)[0]
        if stem == base:
            return file_rel
    return None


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
    js_modules = {
        rel: rel
        for rel in files
        if Path(rel).suffix.lower() in JS_SUFFIXES
    }

    for rel, path in files.items():
        suffix = path.suffix.lower()

        if suffix == ".py":
            try:
                tree = ast.parse(path.read_text(encoding="utf-8-sig", errors="replace"))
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

        elif suffix in JS_SUFFIXES:
            text = path.read_text(encoding="utf-8-sig", errors="replace")

            for name, kind in _collect_js_symbols(text):
                db.execute(
                    "MATCH (f:File {path: $file}) "
                    "MERGE (s:Symbol {id: $id}) "
                    "SET s.name = $name, s.kind = $kind, s.path = $file "
                    "MERGE (f)-[:DEFINES]->(s)",
                    {
                        "file": rel,
                        "id": node_id("Symbol", f"{rel}::{name}"),
                        "name": name,
                        "kind": kind,
                    },
                )
                stats["symbols"] += 1

            seen: set[str] = set()
            for spec in _collect_js_imports(text):
                target = _resolve_js_spec(spec, rel, js_modules)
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
    parser = argparse.ArgumentParser(description="Ingest a repository into Loom.")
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
