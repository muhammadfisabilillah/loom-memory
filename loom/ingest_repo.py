"""Ingest a source repository into the Loom graph."""

from __future__ import annotations

import argparse
import ast
import re
from pathlib import Path

from .db import connect
from .embed import embed_text, vector_call
from .schema import ensure_schema
from .treeparse import ParsedFile, parse_tree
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


def _collect_python_calls(tree: ast.AST) -> list[tuple[str, str]]:
    """(caller qualified name, callee name) for calls inside functions."""
    calls: list[tuple[str, str]] = []

    def callee_name(func) -> str:
        if isinstance(func, ast.Name):
            return func.id
        if isinstance(func, ast.Attribute):
            return func.attr
        return ""

    def walk(node: ast.AST, scope: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qualified = f"{scope}.{child.name}" if scope else child.name
                walk(child, qualified)
            elif isinstance(child, ast.ClassDef):
                walk(child, f"{scope}.{child.name}" if scope else child.name)
            else:
                if scope and isinstance(child, ast.Call):
                    name = callee_name(child.func)
                    if name:
                        calls.append((scope, name))
                walk(child, scope)

    walk(tree, "")
    return calls


def _collect_python_inherits(tree: ast.AST) -> list[tuple[str, str]]:
    inherits: list[tuple[str, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for base in node.bases:
                target = base
                if isinstance(target, ast.Subscript):
                    target = target.value
                if isinstance(target, ast.Name):
                    inherits.append((node.name, target.id))
                elif isinstance(target, ast.Attribute):
                    inherits.append((node.name, target.attr))
    return inherits


_HTTP_METHODS = {"get", "post", "put", "delete", "patch", "head", "options"}


def _collect_python_routes(tree: ast.AST) -> list[tuple[str, str, str]]:
    """(method, path, handler) from Flask/FastAPI-style decorators."""
    routes: list[tuple[str, str, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            if not (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)):
                continue
            method = dec.func.attr.lower()
            if method == "route":
                method_name = "ANY"
            elif method in _HTTP_METHODS:
                method_name = method.upper()
            else:
                continue
            if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
                routes.append((method_name, dec.args[0].value, node.name))
    return routes


_GO_FUNC = re.compile(r"^func\s+(?:\(([^)]*)\)\s*)?([A-Za-z_]\w*)\s*\(", re.MULTILINE)
_RUST_FUNC = re.compile(r"\bfn\s+([A-Za-z_]\w*)\s*(?:[<(])", re.MULTILINE)
_RUST_TYPE = re.compile(r"\b(?:struct|enum|trait|union)\s+([A-Za-z_]\w*)", re.MULTILINE)
_JAVA_TYPE = re.compile(r"\b(?:class|interface|enum)\s+([A-Za-z_]\w*)", re.MULTILINE)
_JAVA_METHOD = re.compile(
    r"^\s*(?:public|private|protected|static|final|abstract|synchronized|\s)+"
    r"[\w<>\[\],?\s]+?\s([A-Za-z_]\w*)\s*\([^)]*\)\s*(?:throws[^{]+)?\{", re.MULTILINE)
_CALL_WORD = re.compile(r"\b([A-Za-z_]\w*)\s*\(")
_SKIP_CALLS = {"if", "for", "while", "switch", "return", "sizeof", "match", "catch"}


def _segment_calls(text: str, fn_starts: list[tuple[int, str]]) -> list[tuple[str, str]]:
    """Attribute `name(` occurrences to the enclosing function by position."""
    calls: list[tuple[str, str]] = []
    starts = sorted(fn_starts)
    for index, (start, caller) in enumerate(starts):
        end = starts[index + 1][0] if index + 1 < len(starts) else len(text)
        for match in _CALL_WORD.finditer(text, start, end):
            name = match.group(1)
            if name in _SKIP_CALLS or match.start(1) < start + 24:
                continue
            calls.append((caller, name))
    return calls


def _fallback_parse(suffix: str, text: str) -> ParsedFile:
    """Regex parser used when tree-sitter grammars are unavailable."""
    out = ParsedFile()
    if suffix == ".go":
        for m in _GO_FUNC.finditer(text):
            recv, name = m.group(1), m.group(2)
            qualified = name
            if recv:
                parts = recv.replace("&", " ").replace("*", " ").split()
                if parts:
                    qualified = f"{parts[-1]}.{name}"
            out.symbols.append((qualified, "function", text.count("\n", 0, m.start()) + 1))
        out.imports = re.findall(r'"([^"]+)"', text.split(")", 1)[0]) if "import" in text else []
        out.imports = [i for i in out.imports if "/" in i or i.startswith(".")]
        out.calls = _segment_calls(text, [(m.start(), m.group(2)) for m in _GO_FUNC.finditer(text) if m.group(1) is None])
    elif suffix == ".rs":
        for m in _RUST_TYPE.finditer(text):
            out.symbols.append((m.group(1), "class", text.count("\n", 0, m.start()) + 1))
        for m in _RUST_FUNC.finditer(text):
            if m.group(1) in ("if", "for", "while", "match"):
                continue
            out.symbols.append((m.group(1), "function", text.count("\n", 0, m.start()) + 1))
        out.imports = re.findall(r"use\s+([^;{]+);", text)
        out.calls = _segment_calls(text, [(m.start(), m.group(1)) for m in _RUST_FUNC.finditer(text)])
    elif suffix == ".java":
        for m in _JAVA_TYPE.finditer(text):
            out.symbols.append((m.group(1), "class", text.count("\n", 0, m.start()) + 1))
        for m in re.finditer(r"\bextends\s+([A-Za-z_]\w*)", text):
            owner = _JAVA_TYPE.search(text[: m.start()])
            if owner:
                out.inherits.append((owner.group(1), m.group(1)))
        found = {s[0] for s in out.symbols}
        for m in _JAVA_METHOD.finditer(text):
            if m.group(1) not in found and m.group(1) not in _SKIP_CALLS:
                out.symbols.append((m.group(1), "function", text.count("\n", 0, m.start()) + 1))
                found.add(m.group(1))
        out.imports = re.findall(r"import\s+(?:static\s+)?([\w.]+);", text)
        out.calls = _segment_calls(text, [(m.start(), m.group(1)) for m in _JAVA_METHOD.finditer(text)])
    elif suffix in JS_SUFFIXES:
        out.symbols = [(name, kind, 0) for name, kind in _collect_js_symbols(text)]
        out.imports = _collect_js_imports(text)
    return out


def _scan_routes(suffix: str, text: str) -> list[tuple[str, str, str | None]]:
    """Heuristic route extraction for Go/JS/Java (Python uses AST)."""
    routes: list[tuple[str, str, str | None]] = []
    if suffix == ".go":
        for m in re.finditer(r'\bHandle(?:Func)?\s*\(\s*"([^"]+)"\s*,\s*([A-Za-z_][\w.]*)', text):
            routes.append(("ANY", m.group(1), m.group(2).split(".")[-1]))
    elif suffix in JS_SUFFIXES:
        for m in re.finditer(r'\.(get|post|put|delete|patch|route)\s*\(\s*["\']([^"\']+)["\']\s*(?:,\s*([A-Za-z_$][\w$.]*))?', text):
            method = m.group(1).upper() if m.group(1) != "route" else "ANY"
            handler = m.group(3).split(".")[-1] if m.group(3) else None
            routes.append((method, m.group(2), handler))
    elif suffix == ".java":
        for m in re.finditer(r'@(Get|Post|Put|Delete|Patch)Mapping\(\s*(?:value\s*=\s*)?"([^"]+)"', text):
            following = re.search(r"\b([A-Za-z_]\w*)\s*\(", text[m.end():])
            handler = following.group(1) if following else None
            routes.append((m.group(1).upper(), m.group(2), handler))
    return routes


def _go_module(root: Path) -> str:
    go_mod = root / "go.mod"
    if go_mod.is_file():
        for line in go_mod.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            line = line.strip()
            if line.startswith("module "):
                return line.removeprefix("module ").strip()
    return ""


def _resolve_go_imports(raws, files: dict[str, Path], module: str) -> set[str]:
    targets: set[str] = set()
    if not module:
        return targets
    for raw in raws:
        if not raw.startswith(module):
            continue
        sub = raw[len(module):].strip("/")
        if sub:
            targets.update(f for f in files if f.startswith(sub + "/") and f.endswith(".go"))
    return targets


def _resolve_rust_imports(raws, rel: str, files: dict[str, Path]) -> set[str]:
    targets: set[str] = set()
    parent_parts = Path(rel).parts[:-1]
    for raw in raws:
        segments = [s for s in raw.strip().split("::") if s and s != "*"]
        if not segments:
            continue
        if segments[0] == "crate":
            base: list[str] = ["src"]
            segments = segments[1:]
        elif segments[0] == "self":
            base = list(parent_parts)
            segments = segments[1:]
        elif segments[0] == "super":
            ups = 0
            while segments and segments[0] == "super":
                ups += 1
                segments = segments[1:]
            base = list(parent_parts[: max(0, len(parent_parts) - ups)])
        else:
            # External crate or std: only local `src/<name>` matches below.
            base = ["src"]
        if not segments:
            continue
        # The path may name an item inside a module (`crate::util::helper`
        # lives in src/util.rs): try progressively shorter module prefixes.
        for end in range(len(segments), 0, -1):
            head = segments[:end]
            joined = "/".join([*base, *head])
            hit = next(
                (c for c in (joined + ".rs", joined + "/mod.rs") if c in files), None)
            if hit:
                targets.add(hit)
                break
            suffix = "/" + "/".join(head) + ".rs"
            matches = [f for f in files if f.endswith(suffix)]
            if len(matches) == 1:
                targets.add(matches[0])
                break
    return targets


def _resolve_java_imports(raws, files: dict[str, Path]) -> set[str]:
    targets: set[str] = set()
    for raw in raws:
        cleaned = raw.removeprefix("static ").strip().removesuffix(".*")
        suffix = "/" + cleaned.replace(".", "/") + ".java"
        targets.update(f for f in files if f.endswith(suffix) or f == suffix[1:])
    return targets


def _is_config_file(rel: str) -> bool:
    name = Path(rel).name.lower()
    if name.startswith(".env"):
        return True
    stem = Path(rel).stem.lower()
    return (
        stem.startswith("config") or "config" in stem or "settings" in stem
        or Path(rel).suffix.lower() in {".toml", ".yaml", ".yml", ".ini", ".cfg", ".properties"}
        or name in {"docker-compose.yml", "docker-compose.yaml"}
    )


def _test_target(rel: str, files: dict[str, Path]) -> str | None:
    """Implementation file a test file exercises, by naming convention."""
    path = Path(rel)
    stem, suffix = path.stem, path.suffix
    candidates: list[str] = []
    if suffix == ".py":
        if stem.startswith("test_"):
            candidates.append(stem[5:] + suffix)
        elif stem.endswith("_test"):
            candidates.append(stem[:-5] + suffix)
    elif suffix == ".go" and stem.endswith("_test"):
        candidates.append(stem[:-5] + suffix)
    elif suffix == ".java":
        for prefix, cut in (("", "Test"), ("", "Tests")):
            if stem.endswith(cut) and len(stem) > len(cut):
                candidates.append(stem[: -len(cut)] + suffix)
        if stem.startswith("Test") and len(stem) > 4:
            candidates.append(stem[4:] + suffix)
    elif suffix in JS_SUFFIXES:
        for infix in (".test", ".spec"):
            if stem.endswith(infix):
                candidates.append(stem[: -len(infix)] + suffix)
    for candidate in candidates:
        same_dir = path.with_name(candidate).as_posix()
        if same_dir in files:
            return same_dir
        by_name = [f for f in files if Path(f).name == candidate]
        if len(by_name) == 1:
            return by_name[0]
    return None


def _resolve_symbol_edges(db, files: dict[str, Path], processed: dict[str, dict]) -> dict:
    """Second pass: CALLS, INHERITS, Route HANDLES/EXPOSES, TESTS_FOR edges.

    Resolution prefers same-file, then directly-imported files, then a
    unique global definition; ambiguous names get no edge rather than a
    wrong one. Outgoing edges of processed files are cleared first, so
    removed calls/routes stop existing.
    """
    rows = list(db.execute(
        "MATCH (s:Symbol) RETURN s.id AS id, s.name AS name, s.path AS path"))
    by_pair = {(r["path"], r["name"]): r["id"] for r in rows}
    by_name: dict[str, list[dict]] = {}
    by_suffix: dict[str, list[dict]] = {}
    for row in rows:
        by_name.setdefault(row["name"], []).append(row)
        by_suffix.setdefault(row["name"].split(".")[-1], []).append(row)

    by_id = {r["id"]: r for r in rows}

    def find(callee: str, caller_rel: str, targets: set[str],
             preferred_paths: set[str] | None = None):
        exact = by_name.get(callee) or []
        suffix_matches = by_suffix.get(callee.split(".")[-1]) or []
        candidates = list({c["id"]: c for c in [*exact, *suffix_matches]}.values())
        if not candidates:
            return None
        same = sorted((c for c in candidates if c["path"] == caller_rel), key=lambda c: c["id"])
        if same:
            return same[0]["id"]
        if preferred_paths:
            preferred = sorted(
                (c for c in candidates if c["path"] in preferred_paths),
                key=lambda c: c["id"])
            if preferred:
                return preferred[0]["id"]
        imported = sorted((c for c in candidates if c["path"] in targets), key=lambda c: c["id"])
        if imported:
            return imported[0]["id"]
        return candidates[0]["id"] if len(candidates) == 1 else None

    def caller_id(rel: str, caller: str):
        if (rel, caller) in by_pair:
            return by_pair[(rel, caller)]
        suffix_matches = [
            r for r in rows if r["path"] == rel and r["name"].split(".")[-1] == caller.split(".")[-1]
        ]
        return suffix_matches[0]["id"] if len(suffix_matches) == 1 else None

    stats = {"calls": 0, "inherits": 0, "routes": 0, "tests_for": 0}
    for rel, data in processed.items():
        db.execute("MATCH (s:Symbol {path: $p})-[r:CALLS]->() DELETE r", {"p": rel})
        db.execute("MATCH (s:Symbol {path: $p})-[r:INHERITS]->() DELETE r", {"p": rel})
        db.execute("MATCH (f:File {path: $p})-[:EXPOSES]->(r:Route) DETACH DELETE r", {"p": rel})
        db.execute("MATCH (f:File {path: $p})-[r:TESTS_FOR]->() DELETE r", {"p": rel})

        call_edges = set()
        for caller, callee in data["calls"]:
            src = caller_id(rel, caller)
            # Inherited-method calls (Foo.run -> helper) prefer the parent
            # class's file over unrelated same-named functions elsewhere.
            parent_paths = set()
            for child, parent in data["inherits"]:
                if caller == child or caller.startswith(child + "."):
                    parent_id = find(parent, rel, data["targets"])
                    if parent_id and parent_id in by_id:
                        parent_paths.add(by_id[parent_id]["path"])
            dst = find(callee, rel, data["targets"], preferred_paths=parent_paths)
            if src and dst:
                call_edges.add((src, dst))
        for src, dst in call_edges:
            db.execute(
                "MATCH (a:Symbol {id: $s}), (b:Symbol {id: $d}) MERGE (a)-[:CALLS]->(b)",
                {"s": src, "d": dst})
        stats["calls"] += len(call_edges)

        inherit_edges = set()
        for child, parent in data["inherits"]:
            src = caller_id(rel, child)
            dst = find(parent, rel, data["targets"])
            if src and dst and src != dst:
                inherit_edges.add((src, dst))
        for src, dst in inherit_edges:
            db.execute(
                "MATCH (a:Symbol {id: $s}), (b:Symbol {id: $d}) MERGE (a)-[:INHERITS]->(b)",
                {"s": src, "d": dst})
        stats["inherits"] += len(inherit_edges)

        for method, route_path, handler in data["routes"]:
            route_id = node_id("Route", f"{rel}:{method}:{route_path}")
            db.execute(
                "MATCH (f:File {path: $file}) MERGE (r:Route {id: $id}) "
                "SET r.method = $method, r.path = $route_path, r.handler = $handler "
                "MERGE (f)-[:EXPOSES]->(r)",
                {"file": rel, "id": route_id, "method": method,
                 "route_path": route_path, "handler": handler})
            stats["routes"] += 1
            if handler:
                handler_id = find(handler, rel, data["targets"])
                if handler_id:
                    db.execute(
                        "MATCH (s:Symbol {id: $s}), (r:Route {id: $r}) MERGE (s)-[:HANDLES]->(r)",
                        {"s": handler_id, "r": route_id})

        target = _test_target(rel, files)
        if target and target != rel:
            db.execute(
                "MATCH (a:File {path: $s}), (b:File {path: $d}) MERGE (a)-[:TESTS_FOR]->(b)",
                {"s": rel, "d": target})
            stats["tests_for"] += 1
    return stats


def _sync_package_deps(db, root: Path, project_name: str) -> int:
    """Project -[:DEPENDS_ON]->Package from pyproject.toml / package.json."""
    names: set[str] = set()
    manifest = root / "pyproject.toml"
    if manifest.is_file():
        try:
            import tomllib

            data = tomllib.loads(manifest.read_text(encoding="utf-8-sig"))
            for dep in data.get("project", {}).get("dependencies", []) or []:
                match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", str(dep))
                if match:
                    names.add(match.group(1))
        except Exception:
            pass
    manifest = root / "package.json"
    if manifest.is_file():
        try:
            import json

            data = json.loads(manifest.read_text(encoding="utf-8-sig"))
            for key in ("dependencies", "devDependencies"):
                names.update((data.get(key) or {}).keys())
        except Exception:
            pass
    for name in sorted(names):
        db.execute(
            "MATCH (p:Project {name: $project}) MERGE (k:Package {name: $name}) "
            "MERGE (p)-[:DEPENDS_ON]->(k)",
            {"project": project_name, "name": name},
        )
    return len(names)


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
    stats = {"files": 0, "symbols": 0, "imports": 0, "pruned": 0, "renamed": 0,
             "calls": 0, "inherits": 0, "routes": 0, "tests_for": 0}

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
            "SET f.path = $path, f.language = $language, f.size = $size, f.mtime = $mtime, "
            "f.is_config = $is_config "
            "MERGE (p)-[:CONTAINS]->(f)",
            {
                "project": project_name,
                "id": node_id("File", rel),
                "path": rel,
                "language": detect_language(path),
                "size": st.st_size,
                "mtime": st.st_mtime_ns,
                "is_config": _is_config_file(rel),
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
    go_module = _go_module(root)
    processed: dict[str, dict] = {}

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
            processed[rel] = {
                "calls": _collect_python_calls(tree),
                "inherits": _collect_python_inherits(tree),
                "routes": _collect_python_routes(tree),
                "targets": seen,
            }

        elif suffix in JS_SUFFIXES or suffix in (".go", ".rs", ".java"):
            raw = path.read_bytes()
            text = raw.decode("utf-8-sig", errors="replace")
            lang_key = {".go": "go", ".rs": "rust", ".java": "java",
                        ".ts": "typescript", ".tsx": "tsx"}.get(suffix, "javascript")
            parsed = parse_tree(lang_key, raw)
            if parsed is None:
                parsed = _fallback_parse(suffix, text)

            _prune_stale_symbols(db, rel, {name for name, _, _ in parsed.symbols})
            for name, kind, line in parsed.symbols:
                vector = embed_text(f"{name} {kind} {rel}")
                db.execute(
                    "MATCH (f:File {path: $file}) "
                    "MERGE (s:Symbol {id: $id}) "
                    "SET s.name = $name, s.kind = $kind, s.path = $file, s.line = $line, "
                    f"s.embedding = {vector_call(len(vector))} "
                    "MERGE (f)-[:DEFINES]->(s)",
                    {
                        "file": rel,
                        "id": node_id("Symbol", f"{rel}::{name}"),
                        "name": name,
                        "kind": kind,
                        "line": line or 0,
                        "embedding": vector,
                    },
                )
                stats["symbols"] += 1

            if suffix in JS_SUFFIXES:
                specs = list(dict.fromkeys([*_collect_js_imports(text), *parsed.imports]))
                seen = {
                    target
                    for spec in specs
                    if (target := _resolve_js_spec(spec, rel, js_modules)) and target != rel
                }
            elif suffix == ".go":
                seen = _resolve_go_imports(parsed.imports, files, go_module) - {rel}
            elif suffix == ".rs":
                seen = _resolve_rust_imports(parsed.imports, rel, files) - {rel}
            else:  # java
                seen = _resolve_java_imports(parsed.imports, files) - {rel}
            _sync_import_edges(db, rel, seen)
            stats["imports"] += len(seen)
            processed[rel] = {
                "calls": parsed.calls,
                "inherits": parsed.inherits,
                "routes": _scan_routes(suffix, text),
                "targets": seen,
            }

    if processed:
        stats.update(_resolve_symbol_edges(db, files, processed))
    _sync_package_deps(db, root, project_name)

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
