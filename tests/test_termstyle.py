"""Terminal styling: colour only on a TTY, plain text byte-identical otherwise."""

import io
import os
import re
import tempfile
import unittest
from argparse import Namespace
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from loom.cli import _context
from loom.db import connect
from loom.ingest_repo import ingest_repo
from loom.schema import ensure_schema
from loom.termstyle import Styler, color_enabled

ANSI = re.compile(r"\033\[[0-9;]*m")


class _Tty(io.StringIO):
    def isatty(self):
        return True


class ColorEnabledTest(unittest.TestCase):
    def test_non_tty_is_plain(self):
        self.assertFalse(color_enabled(io.StringIO()))

    def test_tty_is_colored(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertTrue(color_enabled(_Tty()))

    def test_no_color_env_wins_over_tty(self):
        with patch.dict(os.environ, {"NO_COLOR": "1"}, clear=True):
            self.assertFalse(color_enabled(_Tty()))

    def test_no_color_flag_wins_over_tty(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(color_enabled(_Tty(), no_color_flag=True))

    def test_force_color_overrides_non_tty(self):
        with patch.dict(os.environ, {"LOOM_FORCE_COLOR": "1"}, clear=True):
            self.assertTrue(color_enabled(io.StringIO()))

    def test_dumb_term_is_plain(self):
        with patch.dict(os.environ, {"TERM": "dumb"}, clear=True):
            self.assertFalse(color_enabled(_Tty()))


class StylerTest(unittest.TestCase):
    def test_disabled_is_identity(self):
        sty = Styler(False)
        self.assertEqual(sty.header("hello"), "hello")
        self.assertEqual(sty.kind("File"), "[File]")
        self.assertEqual(sty.score(0.5, 4), "0.5000")
        self.assertEqual(sty.dim("x"), "x")

    def test_enabled_wraps_but_text_survives_stripping(self):
        sty = Styler(True)
        for rendered in (sty.header("hello"), sty.kind("Memory"), sty.good("ok"), sty.bad("no")):
            self.assertIn("\033[", rendered)
        self.assertEqual(ANSI.sub("", sty.header("hello")), "hello")
        self.assertEqual(ANSI.sub("", sty.kind("Memory")), "[Memory]")


class CliPlainPassthroughTest(unittest.TestCase):
    def test_context_output_has_no_ansi_when_captured(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "db.py").write_text("def connect_db():\n    return None\n", encoding="utf-8")
            db = connect(str(root / "store.rl"))
            ensure_schema(db)
            ingest_repo(db, root, "demo")
            db.close()
            args = Namespace(store=str(root / "store.rl"), key="db.py", depth=3, limit=10,
                             query=None, impact=False, json=False, no_color=False)
            out = io.StringIO()
            with redirect_stdout(out):
                _context(args)
            text = out.getvalue()
            self.assertIn("context for db.py", text)
            self.assertNotIn("\033[", text)


if __name__ == "__main__":
    unittest.main()
