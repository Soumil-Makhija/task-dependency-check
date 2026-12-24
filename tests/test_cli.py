import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class CLITests(unittest.TestCase):
    def invoke(self, content, *arguments):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tasks.json"
            path.write_bytes(content)
            before = path.stat().st_mtime_ns
            result = subprocess.run(
                [sys.executable, "-m", "task_dependency_check", str(path), *arguments],
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(path.read_bytes(), content)
            self.assertEqual(path.stat().st_mtime_ns, before)
            return result

    def test_pipeline_json(self):
        result = self.invoke(b'{"tasks":[{"id":"build","needs":["lint"]},{"id":"lint"}]}', "--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["stages"], [["lint"], ["build"]])
        self.assertEqual(result.stderr, "")

    def test_cycle_reports_partial_plan_and_blocked(self):
        data = {"tasks": [{"id": "a", "needs": ["a"]}, {"id": "b", "needs": ["a"]}, {"id": "c"}]}
        result = self.invoke(json.dumps(data).encode(), "--format", "json")
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["cycle_groups"], [["a"]])
        self.assertEqual(report["blocked"], ["b"])
        self.assertEqual(report["stages"], [["c"]])

    def test_text_report(self):
        result = self.invoke(b'{"tasks":[{"id":"ready"}]}')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Stage 1: ready", result.stdout)
        self.assertIn("All tasks are runnable.", result.stdout)

    def test_invalid_input_has_no_partial_report_or_source_excerpt(self):
        for content in [b'{"tasks":[{"id":"a","needs":["missing"]}]}', b'{"secret-private-value":', b'\xff']:
            with self.subTest(content=content):
                result = self.invoke(content, "--format", "json")
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn("error:", result.stderr)
                self.assertNotIn("secret-private-value", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_invalid_arguments(self):
        result = self.invoke(b'{"tasks":[]}', "--format", "yaml")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
