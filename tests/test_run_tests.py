import json
from pathlib import Path
import tempfile
import unittest

from tools import run_tests as runner


class TestRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        folder = self.root / "tests"
        folder.mkdir()
        (folder / "__init__.py").write_text("", encoding="utf-8")
        (folder / "test_a.py").write_text(
            "import unittest\nVALUE = 0\n"
            "class Checks(unittest.TestCase):\n"
            " def test_private_global(self):\n"
            "  global VALUE\n  self.assertEqual(VALUE, 0)\n  VALUE = 1\n"
            " @unittest.skip('fixture skip')\n"
            " def test_skip(self): pass\n", encoding="utf-8")
        (folder / "test_b.py").write_text(
            "import unittest\n"
            "class Checks(unittest.TestCase):\n"
            " def test_other(self): self.assertTrue(True)\n", encoding="utf-8")

    def test_process_isolation_counts_timing_and_targeted_selection(self):
        report = runner.run([], self.root / "logs", jobs=2, root=self.root)
        self.assertTrue(report["passed"])
        self.assertEqual(report["tests"], 3)
        self.assertEqual(report["skipped"], 1)
        self.assertEqual(len(report["modules"]), 2)
        self.assertTrue(all(row["timings"] for row in report["modules"]))
        replay = runner.run(["tests.test_a.Checks.test_private_global"], self.root / "targeted",
                            jobs=1, previous=self.root / "logs/summary.json", root=self.root)
        self.assertTrue(replay["passed"])  # Worker globals never carry over.
        self.assertEqual(replay["tests"], 1)

    def test_import_failure_assertion_failure_and_empty_suite_fail_closed(self):
        folder = self.root / "tests"
        (folder / "test_fail.py").write_text(
            "import unittest\nclass Checks(unittest.TestCase):\n"
            " def test_bad(self): self.fail('fixture failure')\n", encoding="utf-8")
        (folder / "test_empty.py").write_text("", encoding="utf-8")
        report = runner.run(["tests.test_missing", "tests.test_fail", "tests.test_empty"],
                            self.root / "bad", jobs=2, root=self.root)
        self.assertFalse(report["passed"])
        self.assertEqual(report["failures"], 1)
        self.assertEqual(report["errors"], 1)
        self.assertTrue(all(not row["passed"] for row in report["modules"]))
        self.assertEqual(json.loads((self.root / "bad/summary.json").read_text())["passed"], False)

    def test_timeout_and_output_or_selector_conflicts_are_not_success(self):
        (self.root / "tests/test_slow.py").write_text(
            "import time\nimport unittest\nclass Checks(unittest.TestCase):\n"
            " def test_wait(self): time.sleep(30)\n", encoding="utf-8")
        report = runner.run(["tests.test_slow"], self.root / "timeout", jobs=1,
                            timeout=.2, root=self.root)
        self.assertFalse(report["passed"])
        self.assertIn("TimeoutExpired", report["modules"][0]["error"])
        for names in (["bad/name"], ["tests.test_a", "tests.test_a"],
                      ["tests.test_a", "tests.test_a.Checks"]):
            with self.assertRaises(ValueError):
                runner.run(names, self.root / "unused", root=self.root)
        with self.assertRaises(ValueError):
            runner.run([], self.root / "timeout", root=self.root)
        with self.assertRaises(ValueError):
            runner.run([], self.root / "tests/logs", root=self.root)
        with self.assertRaises(ValueError):
            runner.run([], self.root / "unused", jobs=0, root=self.root)


if __name__ == "__main__":
    unittest.main()
