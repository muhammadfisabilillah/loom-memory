"""Graph health report: circular imports and isolated (orphan) files."""

from __future__ import annotations


def _import_edges(db) -> dict[str, set[str]]:
    edges: dict[str, set[str]] = {}
    for row in db.execute(
        "MATCH (a:File)-[:IMPORTS]->(b:File) RETURN a.path AS src, b.path AS dst"
    ):
        edges.setdefault(row["src"], set()).add(row["dst"])
        edges.setdefault(row["dst"], set())
    return edges


def find_cycles(edges: dict[str, set[str]], limit: int = 20) -> list[list[str]]:
    """Back-edge cycles via iterative DFS, capped at `limit` cycles."""
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {node: WHITE for node in edges}
    cycles: list[list[str]] = []
    seen_cycles: set[tuple[str, ...]] = set()

    for start in sorted(edges):
        if color[start] != WHITE:
            continue
        stack = [(start, iter(sorted(edges.get(start, ()))))]
        path = [start]
        color[start] = GRAY
        while stack and len(cycles) < limit:
            node, neighbours = stack[-1]
            advanced = False
            for nxt in neighbours:
                if color.get(nxt, BLACK) == GRAY:
                    cycle = tuple(path[path.index(nxt):] + [nxt])
                    if cycle not in seen_cycles:
                        seen_cycles.add(cycle)
                        cycles.append(list(cycle))
                    continue
                if color.get(nxt, BLACK) == WHITE:
                    color[nxt] = GRAY
                    path.append(nxt)
                    stack.append((nxt, iter(sorted(edges.get(nxt, ())))))
                    advanced = True
                    break
            if not advanced:
                color[node] = BLACK
                stack.pop()
                path.pop()
    return cycles


def graph_report(db) -> dict:
    edges = _import_edges(db)
    connected: set[str] = set()
    for src, dsts in edges.items():
        if dsts:
            connected.add(src)
            connected.update(dsts)
    all_files = {row["path"] for row in db.execute("MATCH (f:File) RETURN f.path AS path")}
    # A file referenced by anything else (test, note, memory) is not orphaned.
    referenced = set()
    for rel in ("IMPORTS", "TESTS_FOR", "MENTIONS", "ABOUT"):
        referenced.update(
            row["path"]
            for row in db.execute(
                f"MATCH (a)-[r:{rel}]->(f:File) RETURN f.path AS path"
            )
        )
    orphans = sorted((all_files - connected) - referenced)
    cycles = find_cycles(edges)
    return {"cycles": cycles, "cycle_count": len(cycles), "orphans": orphans,
            "orphan_count": len(orphans)}
