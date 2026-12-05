"""Multi-hop context retrieval over the Konteks graph."""

from __future__ import annotations

CONTEXT_QUERY = """
MATCH (seed)
WHERE seed.id = $key OR seed.path = $key OR seed.name = $key OR seed.title = $key
WITH seed LIMIT 1
MATCH p = (seed)-[*1..{depth}]-(ctx)
WHERE ctx <> seed AND NOT ctx:Project
  AND NOT any(n IN nodes(p) WHERE n:Project)
WITH ctx, p ORDER BY length(p)
WITH ctx, collect(p)[0] AS shortest
RETURN labels(ctx)[0] AS kind,
       coalesce(ctx.id, ctx.path, ctx.title, ctx.name) AS key,
       coalesce(ctx.title, ctx.name, ctx.path, ctx.text) AS label,
       length(shortest) AS distance,
       [r IN relationships(shortest) | type(r)] AS via
ORDER BY distance, kind, label
LIMIT $limit
"""


def context_for(db, key: str, depth: int = 3, limit: int = 40) -> list[dict]:
    """Return nodes connected to the seed, ranked by shortest path distance."""
    depth = max(1, min(int(depth), 5))
    limit = max(1, min(int(limit), 200))
    query = CONTEXT_QUERY.format(depth=depth)
    return list(db.execute(query, {"key": key, "limit": limit}))
