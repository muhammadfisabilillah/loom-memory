"""Fase 4: multi-language ingest, CALLS/INHERITS/TESTS_FOR/DEPENDS_ON,
routes, impact analysis, and graph report."""

import tempfile
import unittest
from pathlib import Path

from loom.db import connect
from loom.impact import impact_for
from loom.ingest_repo import ingest_repo
from loom.report import graph_report
from loom.schema import ensure_schema


def write(root: Path, rel: str, text: str) -> None:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


class MultiLangCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        # Go: main calls util.Add across files/packages
        write(self.root, "go.mod", "module example.com/demo\n\ngo 1.22\n")
        write(self.root, "main.go",
              'package main\n\nimport "example.com/demo/pkg/util"\n\n'
              "func main() { util.Add(1, 2) }\n")
        write(self.root, "pkg/util/util.go",
              "package util\n\nfunc Add(a int, b int) int { return a + b }\n")
        # Rust: main calls helper imported from util module
        write(self.root, "src/util.rs", "pub fn helper() {}\n")
        write(self.root, "src/main.rs",
              "use crate::util::helper;\nfn main() { helper(); }\n")
        # Java: Foo extends Bar, run() calls Bar.helper()
        write(self.root, "Bar.java", "class Bar { static void helper() {} }\n")
        write(self.root, "Foo.java",
              "class Foo extends Bar { void run() { helper(); } }\n")
        # Python: inheritance, calls, a route, tests
        write(self.root, "base.py", "class Base:\n    def ping(self):\n        return 1\n")
        write(self.root, "child.py",
              "from base import Base\n\n\nclass Child(Base):\n"
              "    def run(self):\n        return self.ping()\n")
        write(self.root, "api.py",
              "from fastapi import FastAPI\n\napp = FastAPI()\n\n\n"
              '@app.get("/items")\ndef list_items():\n    return []\n')
        write(self.root, "test_child.py", "from child import Child\n")
        # Import chain for impact: top -> mid -> leaf
        write(self.root, "leaf.py", "VALUE = 1\n")
        write(self.root, "mid.py", "from leaf import VALUE\n")
        write(self.root, "top.py", "from mid import VALUE\n")
        # TypeScript: implements + method call
        write(self.root, "types.ts",
              "interface Shape { area(): number }\n"
              "function helper(): number { return 1 }\n"
              "class Square implements Shape { area(): number { return helper(); } }\n")
        # Circular imports + an orphan
        write(self.root, "cycle_a.py", "import cycle_b\n")
        write(self.root, "cycle_b.py", "import cycle_a\n")
        write(self.root, "lonely.py", "def unused():\n    return 0\n")
        write(self.root, "config.yaml", "debug: true\n")
        write(self.root, "pyproject.toml",
              '[project]\nname = "demo"\ndependencies = ["fastapi>=0.115"]\n')

        self.db = connect(str(self.root / "store.rl"))
        ensure_schema(self.db)
        self.stats = ingest_repo(self.db, self.root, "demo")

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def edges(self, rel_type):
        return list(self.db.execute(
            f"MATCH (a)-[:{rel_type}]->(b) RETURN a, b LIMIT 500"))

    def test_go_rust_java_symbols_and_imports(self):
        files = {r["path"] for r in self.db.execute("MATCH (f:File) RETURN f.path AS path")}
        self.assertIn("main.go", files)
        self.assertIn("pkg/util/util.go", files)
        imports = {
            (r["src"], r["dst"]) for r in self.db.execute(
                "MATCH (a:File)-[:IMPORTS]->(b:File) RETURN a.path AS src, b.path AS dst")
        }
        self.assertIn(("main.go", "pkg/util/util.go"), imports)
        self.assertIn(("src/main.rs", "src/util.rs"), imports)
        self.assertIn(("top.py", "mid.py"), imports)

    def test_calls_resolved_across_languages(self):
        calls = {
            (r["src"], r["dst"]) for r in self.db.execute(
                "MATCH (a:Symbol)-[:CALLS]->(b:Symbol) "
                "RETURN a.name AS src, b.name AS dst")
        }
        self.assertIn(("main", "Add"), calls)          # Go
        self.assertIn(("main", "helper"), calls)       # Rust
        self.assertIn(("Foo.run", "Bar.helper"), calls)  # Java
        self.assertIn(("Child.run", "Base.ping"), calls)  # Python (qualified)
        self.assertIn(("Square.area", "helper"), calls)  # TypeScript

    def test_inherits(self):
        inherits = {
            (r["src"], r["dst"]) for r in self.db.execute(
                "MATCH (a:Symbol)-[:INHERITS]->(b:Symbol) "
                "RETURN a.name AS src, b.name AS dst")
        }
        self.assertIn(("Foo", "Bar"), inherits)
        self.assertIn(("Child", "Base"), inherits)
        self.assertIn(("Square", "Shape"), inherits)

    def test_tests_for_and_depends_on(self):
        tests_for = list(self.db.execute(
            "MATCH (a:File)-[:TESTS_FOR]->(b:File) "
            "RETURN a.path AS src, b.path AS dst"))
        self.assertIn(
            {"src": "test_child.py", "dst": "child.py"},
            [{"src": r["src"], "dst": r["dst"]} for r in tests_for],
        )
        deps = [r["name"] for r in self.db.execute(
            "MATCH (p:Project)-[:DEPENDS_ON]->(k:Package) RETURN k.name AS name")]
        self.assertIn("fastapi", deps)

    def test_route_node_and_config_flag(self):
        routes = list(self.db.execute(
            "MATCH (f:File)-[:EXPOSES]->(r:Route) RETURN r.path AS path, r.method AS method"))
        self.assertIn({"path": "/items", "method": "GET"},
                      [{"path": r["path"], "method": r["method"]} for r in routes])
        config = list(self.db.execute(
            "MATCH (f:File {path: 'config.yaml'}) RETURN f.is_config AS c"))
        self.assertTrue(config[0]["c"])

    def test_impact_transitive(self):
        result = impact_for(self.db, "leaf.py")
        self.assertTrue(result["found"])
        by_path = {row["path"]: row["depth"] for row in result["affected"]}
        self.assertEqual(by_path.get("mid.py"), 1)
        self.assertEqual(by_path.get("top.py"), 2)

    def test_report_cycle_and_orphan(self):
        report = graph_report(self.db)
        self.assertGreaterEqual(report["cycle_count"], 1)
        self.assertIn("lonely.py", report["orphans"])
        self.assertNotIn("leaf.py", report["orphans"])


class FallbackTest(unittest.TestCase):
    """Without tree-sitter grammars, regex fallbacks still yield symbols/imports."""

    def test_regex_fallback_for_go_rust_java(self):
        from unittest import mock

        import loom.ingest_repo as ingest_module

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "go.mod", "module example.com/demo\n")
            write(root, "main.go",
                  'package main\nimport "example.com/demo/pkg/util"\nfunc main() { util.Add() }\n')
            write(root, "pkg/util/util.go", "package util\nfunc Add() int { return 1 }\n")
            write(root, "src/util.rs", "pub fn helper() {}\n")
            write(root, "src/main.rs", "use crate::util::helper;\nfn main() { helper(); }\n")
            write(root, "Bar.java", "class Bar { static void helper() {} }\n")
            db = connect(str(root / "store.rl"))
            try:
                ensure_schema(db)
                with mock.patch.object(ingest_module, "parse_tree", return_value=None):
                    ingest_repo(db, root, "demo")
                imports = {
                    (r["src"], r["dst"]) for r in db.execute(
                        "MATCH (a:File)-[:IMPORTS]->(b:File) RETURN a.path AS src, b.path AS dst")
                }
                symbols = {r["name"] for r in db.execute("MATCH (s:Symbol) RETURN s.name AS name")}
            finally:
                db.close()
        self.assertIn(("main.go", "pkg/util/util.go"), imports)
        self.assertIn(("src/main.rs", "src/util.rs"), imports)
        self.assertIn("Add", symbols)
        self.assertIn("Bar", symbols)


if __name__ == "__main__":
    unittest.main()
