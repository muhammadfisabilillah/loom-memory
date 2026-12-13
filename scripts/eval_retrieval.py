"""Retrieval benchmark: Recall@10 and MRR over eval/queries.json.

Each entry is either semantic (`query` -> search_all) or hybrid context
(`seed` + `query` -> hybrid_context). A hit is a row whose kind matches
`expect_kind` and whose label/text/key contains `expect` (case-insensitive).
Exits non-zero when Recall@10 falls below `--min-recall` (default 0.8), so
CI fails on retrieval regressions instead of mere code breakage.
Run `python scripts/check.py` first so the demo store is freshly ingested
(symbols/notes embeddings included).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from loom.db import connect
from loom.retrieve import hybrid_context, search_all
from loom.schema import ensure_schema

ROOT = Path(__file__).resolve().parent.parent
TOP_K = 10


def _haystack(row: dict) -> str:
    return " ".join(str(row.get(f) or "") for f in ("label", "text", "key", "path")).lower()


def _rank(rows: list[dict], expect_kind: str, expect: str) -> int | None:
    needle = expect.lower()
    for index, row in enumerate(rows):
        if row.get("kind") == expect_kind and needle in _haystack(row):
            return index
    return None


def evaluate(db, cases: list[dict]) -> dict:
    ranks: list[int | None] = []
    for case in cases:
        if case.get("seed"):
            rows = hybrid_context(db, case["seed"], case.get("query", ""), limit=40)
        else:
            rows = search_all(db, case["query"], 20)
        rank = _rank(rows, case["expect_kind"], case["expect"])
        ranks.append(rank)
        shown = rank + 1 if rank is not None else "-"
        print(f"  rank={shown:>3}  {case.get('seed', '') or '(semantic)'}  {case['query'][:48]!r} -> {case['expect']!r}")
    found = [r for r in ranks if r is not None]
    recall = sum(1 for r in ranks if r is not None and r < TOP_K) / len(ranks)
    mrr = sum(1.0 / (r + 1) for r in found) / len(ranks)
    return {"recall@10": round(recall, 3), "mrr": round(mrr, 3), "n": len(ranks)}


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate retrieval quality on the demo store.")
    parser.add_argument("--min-recall", type=float, default=0.8)
    parser.add_argument("--queries", default=str(ROOT / "eval" / "queries.json"))
    args = parser.parse_args()

    cases = json.loads(Path(args.queries).read_text(encoding="utf-8"))
    db = connect()
    ensure_schema(db)
    result = evaluate(db, cases)
    print(f"{result} (threshold recall@10 >= {args.min_recall})")
    return 0 if result["recall@10"] >= args.min_recall else 1


if __name__ == "__main__":
    raise SystemExit(main())
