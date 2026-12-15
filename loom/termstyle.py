"""Terminal styling for human-readable CLI output (stdlib only).

Colour is decoration, never information: every colored line reads
identically with colour stripped. Colour is enabled only when stdout is
a real terminal, honoring the `NO_COLOR` convention and `TERM=dumb`,
and can be forced for previews with `LOOM_FORCE_COLOR=1`. `--json`
output never goes through here, and piped output stays plain.
"""

from __future__ import annotations

import os
import sys

_RESET = "\033[0m"
_BOLD = "\033[1m"
_DIM = "\033[2m"
_COLORS = {
    "red": "\033[31m",
    "green": "\033[32m",
    "yellow": "\033[33m",
    "blue": "\033[34m",
    "magenta": "\033[35m",
    "cyan": "\033[36m",
}

# Kind -> colour, shared by ask/context/search listings.
KIND_COLORS = {
    "File": "cyan",
    "Symbol": "magenta",
    "Memory": "yellow",
    "Note": "green",
    "Topic": "blue",
    "Route": "blue",
    "Package": "blue",
}

_windows_vt_ready = False


def _enable_windows_vt() -> None:
    """Enable ANSI escape processing on legacy Windows consoles (best effort)."""
    global _windows_vt_ready
    if _windows_vt_ready or os.name != "nt":
        return
    _windows_vt_ready = True
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        for handle in (ctypes.c_void_p(-11), ctypes.c_void_p(-12)):  # STDOUT/STDERR
            mode = ctypes.c_ulong()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except Exception:
        pass


def color_enabled(stream=None, *, no_color_flag: bool = False) -> bool:
    """True when ANSI colour should be emitted to `stream` (default stdout)."""
    if no_color_flag or os.environ.get("NO_COLOR") or os.environ.get("LOOM_NO_COLOR"):
        return False
    if os.environ.get("LOOM_FORCE_COLOR"):
        return True
    if os.environ.get("TERM") == "dumb":
        return False
    stream = stream if stream is not None else sys.stdout
    try:
        if not stream.isatty():
            return False
    except Exception:
        return False
    _enable_windows_vt()
    return True


class Styler:
    """Wrap text in ANSI codes when enabled; identity when not."""

    def __init__(self, enabled: bool):
        self.enabled = enabled

    @classmethod
    def from_args(cls, args=None, stream=None) -> "Styler":
        return cls(color_enabled(stream, no_color_flag=getattr(args, "no_color", False)))

    def _wrap(self, text, *codes: str) -> str:
        if not self.enabled:
            return str(text)
        return "".join(codes) + str(text) + _RESET

    def bold(self, text) -> str:
        return self._wrap(text, _BOLD)

    def dim(self, text) -> str:
        return self._wrap(text, _DIM)

    def header(self, text) -> str:
        return self._wrap(text, _BOLD, _COLORS["cyan"])

    def good(self, text) -> str:
        return self._wrap(text, _BOLD, _COLORS["green"])

    def warn(self, text) -> str:
        return self._wrap(text, _BOLD, _COLORS["yellow"])

    def bad(self, text) -> str:
        return self._wrap(text, _BOLD, _COLORS["red"])

    def kind(self, kind: str) -> str:
        color = KIND_COLORS.get(kind)
        if not color:
            return f"[{kind}]"
        return self._wrap(f"[{kind}]", _COLORS[color])

    def score(self, value: float, digits: int = 2) -> str:
        text = f"{value:.{digits}f}"
        if not self.enabled:
            return text
        color = "green" if value >= 0.5 else "yellow" if value >= 0.1 else "red"
        return self._wrap(text, _COLORS[color])
