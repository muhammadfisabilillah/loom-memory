import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from loom import __version__
from loom.cli import _resolve_question, build_parser


class VersionFlagTest(unittest.TestCase):
    def test_version_flag_prints_version_and_exits_zero(self):
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit) as ctx:
            build_parser().parse_args(["--version"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertEqual(out.getvalue().strip(), f"loom {__version__}")

    def test_no_subcommand_is_an_error(self):
        # A bare `loom` (and a foreign `loom` binary without --version)
        # exit 2 demanding a subcommand.
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
            build_parser().parse_args([])
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("required", err.getvalue())


class AskQuestionResolutionTest(unittest.TestCase):
    def test_bare_ask_parses_with_no_question(self):
        args = build_parser().parse_args(["ask"])
        self.assertIsNone(args.question)

    def test_explicit_question_wins_without_touching_stdin(self):
        with patch.object(sys, "stdin", io.StringIO("ignored\n")):
            self.assertEqual(_resolve_question("What is db.py?"), "What is db.py?")

    def test_piped_line_is_used_as_question(self):
        with patch.object(sys, "stdin", io.StringIO("What is connected to loom/db.py?\n")):
            self.assertEqual(_resolve_question(None), "What is connected to loom/db.py?")

    def test_eof_at_prompt_is_a_usage_error_not_a_traceback(self):
        class _TtyStdin:
            def isatty(self):
                return True

            def readline(self):
                return ""

        err = io.StringIO()
        with patch.object(sys, "stdin", _TtyStdin()), \
                patch("builtins.input", side_effect=EOFError), \
                redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
            _resolve_question(None)
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("loom ask", err.getvalue())

    def test_empty_input_is_a_friendly_usage_error(self):
        err = io.StringIO()
        with patch.object(sys, "stdin", io.StringIO("")), redirect_stderr(err), \
                self.assertRaises(SystemExit) as ctx:
            _resolve_question(None)
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("loom ask", err.getvalue())


if __name__ == "__main__":
    unittest.main()
