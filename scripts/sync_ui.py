"""Build the web/ source into loom/_webui, so a `pip install` ships the UI.

Mode 1: copy the prebuilt ui/ from this repo (no Node needed).
Mode 2: run the Vite build from web/ into loom/_webui (`--build`).
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "ui"
TARGET = ROOT / "loom" / "_webui"


def copy_build() -> None:
    if not (SOURCE / "index.html").is_file():
        raise SystemExit(f"no prebuilt UI at {SOURCE}; run `npm run build` in web/ first")
    if TARGET.exists():
        shutil.rmtree(TARGET)
    shutil.copytree(SOURCE, TARGET)
    print(f"copied {SOURCE} -> {TARGET}")


def vite_build() -> None:
    subprocess.run(["npm", "run", "build"], cwd=ROOT / "web", check=True)
    copy_build()


def main() -> int:
    if "--build" in sys.argv:
        vite_build()
    else:
        copy_build()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
