import io
import unittest
from contextlib import redirect_stderr, redirect_stdout

from loom import __version__
from loom.cli import build_parser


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


if __name__ == "__main__":
    unittest.main()
