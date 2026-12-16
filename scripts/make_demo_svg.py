"""Render a terminal-style SVG demo from real Loom CLI output.

Runs a few read-only commands against a *copy* of the bundled demo
store (data/loom.rl is never modified) and renders the captured output
as a dark terminal SVG at docs/demo/loom-demo.svg. Regenerate anytime:

    python scripts/make_demo_svg.py

For an animated GIF instead, follow docs/demo/README.md (asciinema +
ffmpeg), driving the same commands from docs/demo-script.md.
"""

from __future__ import annotations

import html
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "demo" / "loom-demo.svg"
STORE_SRC = ROOT / "data" / "loom.rl"

COMMANDS: list[list[str]] = [
    ["status"],
    ["ask", "What is connected to loom/db.py?", "--limit", "4"],
    ["context", "loom/db.py", "--limit", "4"],
    ["audit", "loom/context.py", "--limit", "3"],
]


def _run(store: Path, args: list[str]) -> list[str]:
    cmd = [sys.executable, "-m", "loom", "--store", str(store), *args]
    done = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=120)
    text = (done.stdout or done.stderr).strip()
    return text.splitlines() if text else ["(no output)"]


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        store = Path(tmp) / "demo.rl"
        shutil.copyfile(STORE_SRC, store)
        blocks: list[tuple[str, list[str]]] = []
        for args in COMMANDS:
            blocks.append(("loom " + " ".join(args), _run(store, args)))

    lines: list[tuple[str, str]] = []  # (kind, text) kind: cmd|out
    for command, output in blocks:
        lines.append(("cmd", f"$ {command}"))
        for line in output:
            for piece in textwrap.wrap(line, width=104, subsequent_indent="  ") or [""]:
                lines.append(("out", piece))
        lines.append(("out", ""))

    width, pad, font, leading = 920, 24, 13, 19
    height = pad * 2 + 34 + len(lines) * leading
    body = []
    for i, (kind, text) in enumerate(lines):
        y = pad + 34 + i * leading
        color = "#7ee787" if kind == "cmd" else "#d6deeb"
        weight = ' font-weight="bold"' if kind == "cmd" else ""
        body.append(
            f'<text x="{pad}" y="{y}" fill="{color}"{weight}>{html.escape(text)}</text>'
        )
    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="Consolas, Menlo, monospace" font-size="{font}">',
        f'<rect width="{width}" height="{height}" rx="10" fill="#0d1117"/>',
        '<circle cx="34" cy="24" r="6" fill="#ff5f57"/><circle cx="54" cy="24" r="6" fill="#febc2e"/>'
        '<circle cx="74" cy="24" r="6" fill="#28c840"/>',
        f'<text x="94" y="28" fill="#8b949e">loom demo — pip install loom-context-graph</text>',
        *body,
        "</svg>",
        "",
    ])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(svg, encoding="utf-8")
    print(f"wrote {OUT} ({len(lines)} lines)")


if __name__ == "__main__":
    main()
