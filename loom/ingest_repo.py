"""Ingest a source repository into the Loom graph."""

from __future__ import annotations

import argparse
import ast
import re
from pathlib import Path

from .db import connect
from .embed import embed_text, vector_call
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


def _prune_stale_symbols(db, rel: str, keep_names: set[str]) -> int:
    """Delete Symbol nodes of `rel` whose names are gone from the new parse."""
    rows = list(db.execute(
        "MATCH (f:File {path: $file})-[:DEFINES]->(s:Symbol) RETURN s.name AS name, s.id AS id",
        {"file": rel},
    ))
    removed = 0
    for row in rows:
        if row["name"] not in keep_names:
            db.execute("MATCH (s:Symbol {id: $id}) DETACH DELETE s", {"id": row["id"]})
            removed += 1
    return removed


def _sync_import_edges(db, rel: str, targets: set[str]) -> None:
    """Make outgoing IMPORTS of `rel` exactly `targets` (drops stale edges)."""
    rows = list(db.execute(
        "MATCH (a:File {path: $src})-[:IMPORTS]->(b:File) RETURN b.path AS path",
        {"src": rel},
    ))
    for row in rows:
        if row["path"] not in targets:
            db.execute(
                "MATCH (a:File {path: $src})-[r:IMPORTS]->(b:File {path: $dst}) DELETE r",
                {"src": rel, "dst": row["path"]},
            )
    for target in targets:
        db.execute(
            "MATCH (a:File {path: $src}), (b:File {path: $dst}) "
            "MERGE (a)-[:IMPORTS]->(b)",
            {"src": rel, "dst": target},
        )


def _symbol_names(db, rel: str) -> set[str]:
    return {
        row["name"]
        for row in db.execute(
            "MATCH (f:File {path: $file})-[:DEFINES]->(s:Symbol) RETURN s.name AS name",
            {"file": rel},
        )
    }


def _migrate_renames(db, existing: dict, deleted: set[str], new: set[str],
                     files: dict[str, Path]) -> dict[str, str]:
    """Move ABOUT/MENTIONS edges when a file was renamed.

    A deleted/new pair matches when sizes are equal and either the basename
    is unchanged (move) or their symbol names overlap (rename). Pairing must
    be the unique best candidate on both sides; anything ambiguous falls
    through to plain pruning.
    """
    candidates: list[tuple[int, str, str]] = []  # (score, old, new)
    for old in deleted:
        old_symbols = _symbol_names(db, old)
        for new_rel in new:
            if existing.get(old, 0) != files[new_rel].stat().st_size:
                continue
            overlap = len(old_symbols & _symbol_names(db, new_rel))
            same_basename = Path(old).name == Path(new_rel).name
            if overlap or same_basename:
                candidates.append((overlap + (1 if same_basename else 0), old, new_rel))

    renames: dict[str, str] = {}
    used_new: set[str] = set()
    for _score, old, new_rel in sorted(candidates, reverse=True):
        if old in renames or new_rel in used_new:
            continue
        # Require a unique best score for this old file.
        rivals = [c for c in candidates if c[1] == old and c[2] != new_rel]
        if rivals and max(r[0] for r in rivals) >= _score:
            continue
        renames[old] = new_rel
        used_new.add(new_rel)

    for old, new_rel in renames.items():
        db.execute(
            "MATCH (m:Memory)-[:ABOUT]->(o:File {path: $old}), (n:File {path: $new}) "
            "MERGE (m)-[:ABOUT]->(n)", {"old": old, "new": new_rel})
        db.execute(
            "MATCH (t:Note)-[:MENTIONS]->(o:File {path: $old}), (n:File {path: $new}) "
            "MERGE (t)-[:MENTIONS]->(n)", {"old": old, "new": new_rel})
        db.execute(
            "MATCH (m:Memory)-[:ABOUT]->(so:Symbol {path: $old}), (sn:Symbol {path: $new}) "
            "WHERE so.name = sn.name MERGE (m)-[:ABOUT]->(sn)",
            {"old": old, "new": new_rel})
    return renames


def _prune_deleted(db, deleted: set[str]) -> int:
    """Detach-delete File nodes (and their Symbols) that no longer exist."""
    removed = 0
    for rel in deleted:
        db.execute(
            "MATCH (f:File {path: $path})-[:DEFINES]->(s:Symbol) DETACH DELETE s",
            {"path": rel})
        db.execute("MATCH (f:File {path: $path}) DETACH DELETE f", {"path": rel})
        removed += 1
    return removed


def ingest_repo(db, root: str | Path = ".", project_name: str | None = None,
                only: set[str] | None = None, prune: bool = True) -> dict:
    """Build File, Symbol, IMPORTS and DEFINES data for a repository.

    `only` restricts symbol/import (re)processing to those relative paths
    (incremental mode used by `loom watch`); file nodes are still upserted
    for new/changed paths. With `prune`, files that vanished from disk are
    removed from the graph (rename migration runs first).
    """
    root = Path(root).resolve()
    project_name = project_name or root.name
    stats = {"files": 0, "symbols": 0, "imports": 0, "pruned": 0, "renamed": 0}

    db.execute("MERGE (p:Project {name: $name})", {"name": project_name})

    existing = {
        row["path"]: row["size"] or 0
        for row in db.execute("MATCH (f:File) RETURN f.path AS path, f.size AS size")
    }

    files: dict[str, Path] = {}
    for path in iter_source_files(root):
        rel = relative_path(path, root)
        files[rel] = path
        if only is not None and rel not in only and rel in existing:
            continue
        st = path.stat()
        db.execute(
            "MATCH (p:Project {name: $project}) "
            "MERGE (f:File {id: $id}) "
            "SET f.path = $path, f.language = $language, f.size = $size, f.mtime = $mtime "
            "MERGE (p)-[:CONTAINS]->(f)",
            {
                "project": project_name,
                "id": node_id("File", rel),
                "path": rel,
                "language": detect_language(path),
                "size": st.st_size,
                "mtime": st.st_mtime_ns,
            },
        )
        stats["files"] += 1

    new_paths = set(files) - set(existing)
    deleted_paths = set(existing) - set(files)

    modules = {_module_name(rel): rel for rel in files}
    js_modules = {
        rel: rel
        for rel in files
        if Path(rel).suffix.lower() in JS_SUFFIXES
    }

    for rel, path in files.items():
        if only is not None and rel not in only and rel not in new_paths:
            continue
        suffix = path.suffix.lower()

        if suffix == ".py":
            try:
                tree = ast.parse(path.read_text(encoding="utf-8-sig", errors="replace"))
            except SyntaxError:
                continue

            parsed_symbols = _collect_symbols(tree)
            _prune_stale_symbols(db, rel, {name for name, _, _ in parsed_symbols})
            for symbol, kind, line in parsed_symbols:
                vector = embed_text(f"{symbol} {kind} {rel}")
                db.execute(
                    "MATCH (f:File {path: $file}) "
                    "MERGE (s:Symbol {id: $id}) "
                    "SET s.name = $name, s.kind = $kind, s.path = $file, s.line = $line, "
                    f"s.embedding = {vector_call(len(vector))} "
                    "MERGE (f)-[:DEFINES]->(s)",
                    {
                        "file": rel,
                        "id": node_id("Symbol", f"{rel}::{symbol}"),
                        "name": symbol,
                        "kind": kind,
                        "line": line,
                        "embedding": vector,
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
            _sync_import_edges(db, rel, seen)
            stats["imports"] += len(seen)

        elif suffix in JS_SUFFIXES:
            text = path.read_text(encoding="utf-8-sig", errors="replace")

            parsed_js = _collect_js_symbols(text)
            _prune_stale_symbols(db, rel, {name for name, _ in parsed_js})
            for name, kind in parsed_js:
                vector = embed_text(f"{name} {kind} {rel}")
                db.execute(
                    "MATCH (f:File {path: $file}) "
                    "MERGE (s:Symbol {id: $id}) "
                    "SET s.name = $name, s.kind = $kind, s.path = $file, "
                    f"s.embedding = {vector_call(len(vector))} "
                    "MERGE (f)-[:DEFINES]->(s)",
                    {
                        "file": rel,
                        "id": node_id("Symbol", f"{rel}::{name}"),
                        "name": name,
                        "kind": kind,
                        "embedding": vector,
                    },
                )
                stats["symbols"] += 1

            seen: set[str] = set()
            for spec in _collect_js_imports(text):
                target = _resolve_js_spec(spec, rel, js_modules)
                if target is None or target == rel or target in seen:
                    continue
                seen.add(target)
            _sync_import_edges(db, rel, seen)
            stats["imports"] += len(seen)

    if prune:
        renames = _migrate_renames(db, existing, deleted_paths, new_paths, files)
        stats["renamed"] = len(renames)
        stats["pruned"] = _prune_deleted(db, deleted_paths)

    from .status import touch_last_ingest

    touch_last_ingest(db, project_name)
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
