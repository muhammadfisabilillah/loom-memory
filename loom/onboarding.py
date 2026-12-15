"""Onboarding mode (Fase 7): ask the codebase, with graph citations.

`loom ask "<question>"` answers from the graph — never from a language
model (Loom is the context provider, not the agent). Every piece of
evidence carries a citation: the graph path it was reached by
(`seed -[IMPORTS]-> target`), or an honest `VECTOR match` marker for
semantic-only hits. Answers with at least one graph-cited item are
`grounded`; unanchored questions fall back to semantic search and say so.
"""

from __future__ import annotations

import re

from .context import context_for
from .retrieve import hybrid_context, search_all

_MAX_ANCHORS = 3
_PATH_SUFFIXES = (".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".rs", ".java", ".md", ".txt", ".toml", ".json")


def _is_path_like(candidate: str) -> bool:
    return "/" in candidate or candidate.lower().endswith(_PATH_SUFFIXES)


def _mentioned(candidate: str, question: str) -> bool:
    """Did the question actually name this node?

    Path-like candidates match as substrings. Bare names (symbols/topics)
    must appear as whole tokens — otherwise a symbol called `me` "matches"
    inside Indonesian `memakainya`, and `db` matches inside `db.py`,
    producing noise anchors whose VECTOR citations drown the real ones.
    Bare names shorter than 3 chars are too generic to anchor on.
    """
    if _is_path_like(candidate):
        return candidate in question
    if len(candidate) < 3:
        return False
    return re.search(rf"(?<![\w.-]){re.escape(candidate)}(?![\w.-])", question) is not None


def _anchors(db, question: str) -> list[str]:
    """Graph nodes (file paths, symbol names, note titles) named in the question.

    Longest match first so `loom/db.py` wins over `db.py` when both appear;
    anchors subsumed by a longer anchor (`db` inside `loom/db.py`) are dropped.
    """
    candidates: set[str] = set()
    queries = [
        "MATCH (f:File) RETURN f.path AS value",
        "MATCH (s:Symbol) RETURN s.name AS value",
        "MATCH (n:Note) RETURN n.title AS value",
        "MATCH (t:Topic) RETURN t.name AS value",
    ]
    for query in queries:
        try:
            candidates.update(r["value"] for r in db.execute(query) if r["value"])
        except Exception:
            continue
    found = [c for c in candidates if c and _mentioned(c, question)]
    found.sort(key=len, reverse=True)
    kept: list[str] = []
    for candidate in found:
        if any(candidate in longer for longer in kept):
            continue
        kept.append(candidate)
    return kept[:_MAX_ANCHORS]


def _citation(seed: str, row: dict) -> tuple[str, bool]:
    """(citation text, grounded-on-graph?) for one evidence row from `seed`."""
    via = row.get("via") or []
    target = row.get("path") or row.get("label") or row.get("key")
    if via and via != ["VECTOR"]:
        return f"{seed} -[{' > '.join(via)}]-> {target}", True
    return f"VECTOR match for {seed!r}: {target}", False


def ask(db, question: str, limit: int = 10, depth: int = 3) -> dict:
    """Answer a codebase question with cited evidence from the graph."""
    limit = max(1, min(int(limit), 50))
    anchors = _anchors(db, question)

    merged: dict[tuple[str, str], dict] = {}
    if anchors:
        for seed in anchors:
            for row in hybrid_context(db, seed, question, depth=depth, limit=limit * 2):
                citation, grounded = _citation(seed, row)
                key = (row["kind"], str(row["key"]))
                item = merged.get(key)
                if item is None:
                    item = {
                        "kind": row["kind"],
                        "key": row["key"],
                        "label": row.get("label"),
                        "path": row.get("path"),
                        "score": row.get("score", 0),
                        "distance": row.get("distance"),
                        "via": row.get("via") or [],
                        "citations": [],
                        "grounded": False,
                    }
                    merged[key] = item
                if citation not in item["citations"]:
                    item["citations"].append(citation)
                item["grounded"] = item["grounded"] or grounded
                item["score"] = max(item["score"] or 0, row.get("score") or 0)
    else:
        for row in search_all(db, question, limit):
            item = {
                "kind": row["kind"],
                "key": row["key"],
                "label": row.get("label"),
                "path": row.get("path"),
                "score": row.get("score", 0),
                "distance": row.get("distance"),
                "via": row.get("via") or ["VECTOR"],
                "citations": [f"VECTOR match: {row.get('label') or row['key']}"],
                "grounded": False,
            }
            merged[(row["kind"], str(row["key"]))] = item

    evidence = sorted(
        merged.values(), key=lambda r: (-(r["score"] or 0), str(r["label"])),
    )[:limit]
    return {
        "question": question,
        "anchors": anchors,
        "grounded": any(e["grounded"] for e in evidence),
        "evidence": evidence,
    }
