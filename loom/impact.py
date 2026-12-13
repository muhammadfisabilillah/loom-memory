"""Impact analysis: which files transitively depend on a seed file?

Walks IMPORTS (file -> file) and CALLS (symbol -> symbol, lifted to their
files) in reverse from the seed, so changing a utility file lists every
direct and indirect dependent with the depth at which it was reached.
"""

from __future__ import annotations


def _resolve_seed(db, key: str) -> str | None:
    rows = list(db.execute(
        "MATCH (f:File) WHERE f.path = $key OR f.name = $key OR f.path ENDS WITH $suffix "
        "RETURN f.path AS path ORDER BY length(f.path) LIMIT 1",
        {"key": key, "suffix": "/" + key},
    ))
    return rows[0]["path"] if rows else None


def _dependents(db) -> dict[str, set[str]]:
    """Map target file path -> set of dependent file paths."""
    dependents: dict[str, set[str]] = {}
    for row in db.execute(
        "MATCH (a:File)-[:IMPORTS]->(b:File) RETURN a.path AS src, b.path AS dst"
    ):
        dependents.setdefault(row["dst"], set()).add(row["src"])
    for row in db.execute(
        "MATCH (sa:Symbol)-[:CALLS]->(sb:Symbol) "
        "RETURN sa.path AS src, sb.path AS dst"
    ):
        if row["src"] and row["dst"] and row["src"] != row["dst"]:
            dependents.setdefault(row["dst"], set()).add(row["src"])
    return dependents


def impact_for(db, key: str, max_depth: int = 10) -> dict:
    seed = _resolve_seed(db, key)
    if seed is None:
        return {"seed": key, "found": False, "affected": []}
    dependents = _dependents(db)
    seen: dict[str, dict] = {seed: {"path": seed, "depth": 0, "via": seed}}
    frontier = [seed]
    for depth in range(1, max_depth + 1):
        next_frontier = []
        for current in frontier:
            for dep in sorted(dependents.get(current, ())):
                if dep not in seen:
                    seen[dep] = {"path": dep, "depth": depth, "via": current}
                    next_frontier.append(dep)
        frontier = next_frontier
        if not frontier:
            break
    affected = [v for v in seen.values() if v["depth"] > 0]
    affected.sort(key=lambda r: (r["depth"], r["path"]))
    return {"seed": seed, "found": True, "affected": affected}
