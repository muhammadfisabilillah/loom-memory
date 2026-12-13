"""Auto-capture: extract durable facts from transcripts and git history.

Rule-based (no LLM required): sentences with decision/constraint markers
become candidate memories stored as `review_status=pending`. They are
invisible to retrieval until a human accepts them (`loom review`), which
keeps auto-extraction mistakes from silently poisoning agent context.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .memory import remember

_PATH_TOKEN = re.compile(r"(?:[\w.-]+/)*[\w.-]+\.(?:py|js|jsx|ts|tsx|go|rs|java|md|toml|json|yaml|yml)")
_SKIP_END = ("?",)
_SKIP_CONTAINS = ("let me", "i will", "i'll", "todo:", "working on it")

# (pattern, kind, confidence) — first matching pattern wins per sentence.
_PATTERNS: list[tuple[re.Pattern, str, float]] = [
    (re.compile(r"\bdecided?\s+(?:to|that)\b|\bdecision\s*:", re.I), "decision", 0.9),
    (re.compile(r"\b(?:chose|chosen|switched|migrated|moved|settled)\s+(?:to|on|for)\b", re.I), "decision", 0.85),
    (re.compile(r"\bremember\b\s*[:\-]?", re.I), "fact", 0.8),
    (re.compile(r"\b(?:must not|must|never|always|avoid|required|constraint)\b", re.I), "constraint", 0.8),
    (re.compile(r"\bbecause\b", re.I), "decision", 0.65),
]


@dataclass
class Candidate:
    text: str
    about: list[str]
    kind: str
    confidence: float


def _clean(line: str) -> str:
    line = line.strip().lstrip(">*#-+ ").strip()
    line = re.sub(r"^\d{1,2}:\d{2}(:\d{2})?\s*", "", line)
    line = re.sub(r"^(user|assistant|human|agent)\s*:\s*", "", line, flags=re.I)
    return line.strip()


def _sentences(text: str) -> list[str]:
    out: list[str] = []
    in_fence = False
    for raw in text.splitlines():
        if raw.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        line = _clean(raw)
        if not line:
            continue
        # Split prose lines into sentence-ish fragments on ". " boundaries.
        parts = re.split(r"(?<=[.!?])\s+", line)
        out.extend(p.strip() for p in parts if p.strip())
    return out


def extract_candidates(text: str, known_paths: set[str] | None = None) -> list[Candidate]:
    candidates: list[Candidate] = []
    seen: set[str] = set()
    for sentence in _sentences(text):
        lowered = sentence.lower()
        if sentence.endswith(_SKIP_END) or any(s in lowered for s in _SKIP_CONTAINS):
            continue
        if "{" in sentence or sentence.startswith(("import ", "from ", "def ", "class ")):
            continue
        match = None
        for pattern, kind, confidence in _PATTERNS:
            hit = pattern.search(sentence)
            if hit:
                match = (hit, kind, confidence)
                break
        if match is None:
            continue
        hit, kind, confidence = match
        clean = sentence.strip()
        # Drop a leading marker we matched on ("Decision: ...", "remember: ...").
        if hit.start() == 0:
            clean = clean[hit.end():].lstrip(":- ").strip() or clean
        if len(clean) < 20:
            continue
        dedup_key = " ".join(clean.lower().split())
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        tokens = _PATH_TOKEN.findall(clean)
        if known_paths:
            about = sorted({t for t in tokens if t in known_paths})
        else:
            about = sorted(set(tokens))
        candidates.append(Candidate(
            text=clean[:300], about=about, kind=kind, confidence=confidence))
    return candidates


def _known_paths(db) -> set[str]:
    try:
        return {r["path"] for r in db.execute("MATCH (f:File) RETURN f.path AS path")}
    except Exception:
        return set()


def capture_text(db, text: str, source: str = "transcript", project: str | None = None) -> dict:
    """Extract candidates from text and store the new ones as pending."""
    candidates = extract_candidates(text, _known_paths(db))
    stored: list[str] = []
    duplicates = 0
    for candidate in candidates:
        result = remember(
            db, candidate.text, candidate.about, source=f"capture:{source}",
            project=project, confidence=candidate.confidence, dedupe=True,
        )
        if result.get("deduped"):
            duplicates += 1
            continue
        db.execute(
            "MATCH (m:Memory {id: $id}) SET m.review_status = 'pending', m.memory_kind = $kind",
            {"id": result["id"], "kind": candidate.kind},
        )
        stored.append(result["id"])
    return {"extracted": len(candidates), "stored": stored, "duplicates": duplicates}


def capture_commits(db, root: str | Path, count: int = 10, project: str | None = None) -> dict:
    """Extract candidates from the last `count` commit messages (+ touched files)."""
    root = Path(root).resolve()

    def git(*args: str) -> str:
        completed = subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, text=True, timeout=60)
        if completed.returncode != 0:
            raise SystemExit(f"git {' '.join(args[:2])} failed: {completed.stderr.strip()}")
        return completed.stdout

    subjects = git("log", f"-n{count}", "--format=%H%x1f%B%x1e")
    commits = [c.strip() for c in subjects.split("\x1e") if c.strip()]
    stored_total: dict = {"extracted": 0, "stored": [], "duplicates": 0}
    for commit in commits:
        commit_hash, _, body = commit.partition("\x1f")
        files = [
            line for line in git("show", "--name-only", "--format=", commit_hash).splitlines()
            if line.strip()
        ]
        candidates = extract_candidates(body, set(files))
        for candidate in candidates:
            about = sorted(set(candidate.about) | set(files))
            result = remember(
                db, candidate.text, about, source="capture:git",
                project=project, confidence=max(candidate.confidence, 0.7), dedupe=True,
            )
            stored_total["extracted"] += 1
            if result.get("deduped"):
                stored_total["duplicates"] += 1
                continue
            db.execute(
                "MATCH (m:Memory {id: $id}) SET m.review_status = 'pending', "
                "m.memory_kind = $kind, m.source_ref = $ref",
                {"id": result["id"], "kind": candidate.kind, "ref": commit_hash[:12]},
            )
            stored_total["stored"].append(result["id"])
    return stored_total
