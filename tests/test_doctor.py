import tempfile
import unittest
from pathlib import Path

from loom import __version__
from loom.doctor import (
    _command_check,
    _dependencies_check,
    _package_checks,
    _python_check,
    _update_check,
    _version_tuple,
    has_failures,
    run_checks,
)


class PythonCheckTest(unittest.TestCase):
    def test_supported_version_is_ok(self):
        self.assertEqual(_python_check((3, 11)).status, "ok")
        self.assertEqual(_python_check((3, 13)).status, "ok")

    def test_old_version_fails_with_fix(self):
        check = _python_check((3, 10))
        self.assertEqual(check.status, "fail")
        self.assertIn("pip install", check.fix)


class DependenciesCheckTest(unittest.TestCase):
    def test_missing_module_fails_with_fix(self):
        def find_spec(name):
            return None if name == "relate" else object()

        check = _dependencies_check(find_spec)
        self.assertEqual(check.status, "fail")
        self.assertIn("relate", check.detail)
        self.assertIn("pip install", check.fix)


class PackageChecksTest(unittest.TestCase):
    def test_matching_dist_is_ok(self):
        checks = _package_checks(dist_version=__version__, foreign_version=None)
        by_name = {c.name: c for c in checks}
        self.assertEqual(by_name["package"].status, "ok")
        self.assertNotIn("name-collision", by_name)

    def test_stale_dist_metadata_warns_with_fix(self):
        checks = _package_checks(dist_version="0.1.0", foreign_version=None)
        by_name = {c.name: c for c in checks}
        self.assertEqual(by_name["package"].status, "warn")
        self.assertIn("--force-reinstall", by_name["package"].fix)

    def test_missing_dist_warns_with_fix(self):
        checks = _package_checks(dist_version=None, foreign_version=None)
        by_name = {c.name: c for c in checks}
        self.assertEqual(by_name["package"].status, "warn")
        self.assertIn("pip install", by_name["package"].fix)

    def test_foreign_loom_package_fails_with_uninstall_fix(self):
        # The unrelated PyPI project named "loom" shadows this CLI:
        # `loom --version` then fails with "arguments are required: command".
        checks = _package_checks(dist_version=__version__, foreign_version="0.0.18")
        by_name = {c.name: c for c in checks}
        self.assertEqual(by_name["name-collision"].status, "fail")
        self.assertIn("pip uninstall loom", by_name["name-collision"].fix)
        self.assertTrue(has_failures(checks))


class UpdateCheckTest(unittest.TestCase):
    def test_newer_version_warns_with_upgrade_fix(self):
        check = _update_check("0.4.2", "0.4.3")
        self.assertEqual(check.status, "warn")
        self.assertIn("pip install -U loom-context-graph", check.fix)

    def test_current_version_is_ok(self):
        self.assertEqual(_update_check("0.4.3", "0.4.3").status, "ok")

    def test_numeric_compare_not_lexicographic(self):
        self.assertGreater(_version_tuple("0.4.10"), _version_tuple("0.4.2"))

    def test_unreachable_pypi_warns_without_fix_command(self):
        check = _update_check("0.4.3", None)
        self.assertEqual(check.status, "warn")
        self.assertIn("LOOM_CHECK_UPDATES", check.fix)


class CommandCheckTest(unittest.TestCase):
    def test_missing_command_warns(self):
        self.assertEqual(_command_check(None).status, "warn")

    def test_command_in_expected_dir_is_ok(self):
        # Portable paths: hard-coded backslashes break on POSIX CI runners.
        scripts = str(Path("venv") / "Scripts")
        check = _command_check(str(Path("venv") / "Scripts" / "loom.exe"),
                               expected_dirs=[scripts])
        self.assertEqual(check.status, "ok")

    def test_command_elsewhere_warns_about_shadowing(self):
        scripts = str(Path("venv") / "Scripts")
        check = _command_check(str(Path("other") / "Scripts" / "loom.exe"),
                               expected_dirs=[scripts])
        self.assertEqual(check.status, "warn")
        self.assertIn("where loom", check.fix)


class RunChecksTest(unittest.TestCase):
    def test_fresh_project_warns_with_setup_fix(self):
        with tempfile.TemporaryDirectory() as tmp:
            checks = run_checks(project=tmp)
        by_name = {check.name: check for check in checks}
        graph = by_name["graph"]
        # A brand-new home: either no store yet or an empty one.
        self.assertEqual(graph.status, "warn")
        self.assertTrue(graph.fix)
        self.assertFalse(has_failures(checks) or by_name["python"].status == "fail")


if __name__ == "__main__":
    unittest.main()
