"""Git hooks that keep the graph fresh after commit / checkout.

`loom install-hooks` appends a Loom block to the repo's `post-commit` and
`post-checkout` hooks. Existing hook content is preserved; re-running is a
no-op. Hooks never fail the git operation.
"""

from __future__ import annotations

from pathlib import Path

HOOKS = ("post-commit", "post-checkout")
MARKER = "# --- loom ---"


def _git_dir(root: Path) -> Path:
    dot_git = root / ".git"
    if dot_git.is_dir():
        return dot_git
    if dot_git.is_file():  # worktree: ".git" file points at the real dir
        for line in dot_git.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            if line.startswith("gitdir:"):
                return Path(line.split(":", 1)[1].strip())
    raise SystemExit(f"no .git found under {root} — not a git repository?")


def _block(project: str) -> str:
    return (
        f"{MARKER}\n"
        f"# Re-ingest this project into Loom after {project} changes.\n"
        "cd \"$(git rev-parse --show-toplevel 2>/dev/null)\" || exit 0\n"
        f"loom ingest . --project {project} >/dev/null 2>&1 || "
        f"python3 -m loom ingest . --project {project} >/dev/null 2>&1 || "
        f"python -m loom ingest . --project {project} >/dev/null 2>&1 || true\n"
        f"{MARKER} end\n"
    )


def install_hooks(root: str | Path = ".", project_name: str | None = None) -> list[str]:
    """Append the Loom block to post-commit/post-checkout. Returns messages."""
    root = Path(root).resolve()
    project = project_name or root.name
    hooks_dir = _git_dir(root) / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    messages = []
    for name in HOOKS:
        hook = hooks_dir / name
        if hook.exists() and MARKER in hook.read_text(encoding="utf-8-sig", errors="replace"):
            messages.append(f"{name}: already installed")
            continue
        prefix = "#!/bin/sh\n" if not hook.exists() else ""
        with hook.open("a", encoding="utf-8") as handle:
            handle.write(prefix + _block(project))
        try:
            hook.chmod(0o755)
        except OSError:
            pass  # Windows filesystems may not honour the mode; Git Bash handles it.
        messages.append(f"{name}: installed in {hook}")
    return messages
