import tempfile
import unittest
from pathlib import Path

from loom.doctor import _dependencies_check, _python_check, has_failures, run_checks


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
