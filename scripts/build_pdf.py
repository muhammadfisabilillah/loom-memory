"""Render docs/blueprint.md into docs/blueprint.pdf."""

from __future__ import annotations

from pathlib import Path

import markdown
from xhtml2pdf import pisa

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "docs" / "blueprint.md"
OUT = ROOT / "docs" / "blueprint.pdf"

CSS = """
@page { size: A4; margin: 1.8cm; }
body { font-family: Helvetica, sans-serif; font-size: 9.5pt; color: #222222; line-height: 1.45; }
h1 { color: #0f3d3e; font-size: 20pt; border-bottom: 2pt solid #0f3d3e; padding-bottom: 4pt; }
h2 { color: #0f3d3e; font-size: 13pt; margin-top: 14pt; }
h3 { color: #174f50; font-size: 10.5pt; }
p { margin: 4pt 0; }
ul, ol { margin: 4pt 0 4pt 14pt; }
li { margin: 2pt 0; }
code { font-family: Courier; font-size: 8.5pt; background-color: #f2f2f2; }
pre { font-family: Courier; font-size: 7.5pt; background-color: #f5f5f5; padding: 6pt; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0; }
th { background-color: #0f3d3e; color: #ffffff; font-size: 8.5pt; }
th, td { border: 0.5pt solid #999999; padding: 3pt 5pt; font-size: 8.5pt; text-align: left; }
blockquote { color: #555555; border-left: 2pt solid #cccccc; padding-left: 8pt; margin-left: 0; }
hr { border-top: 0.5pt solid #cccccc; }
"""


def main() -> None:
    text = SRC.read_text(encoding="utf-8")
    body = markdown.markdown(text, extensions=["tables", "fenced_code", "sane_lists"])
    html = f"<html><head><meta charset='utf-8'><style>{CSS}</style></head><body>{body}</body></html>"

    with OUT.open("wb") as fh:
        result = pisa.CreatePDF(html, dest=fh, encoding="utf-8")

    if result.err:
        raise SystemExit("PDF generation failed")
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
