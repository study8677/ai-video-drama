import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_validate_and_export import SCRIPT, VALID_TWO, make_project, make_prompt


class JsonPathCliTest(unittest.TestCase):
    def run_cli(self, path, sync=False):
        argv = [sys.executable, "-I", "-B", "-S", "-X", "utf8", str(SCRIPT), str(path)]
        if sync:
            argv.append("--sync-md")
        return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8")

    def test_directory_input(self):
        for sync in (False, True):
            with self.subTest(sync=sync), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                directory = root / "project"
                directory.mkdir()
                parent_storyboard = root / "03_分镜脚本.md"
                child_storyboard = directory / "03_分镜脚本.md"
                parent_storyboard.write_text("original parent storyboard", encoding="utf-8")
                child_storyboard.write_text("original child storyboard", encoding="utf-8")
                result = self.run_cli(directory, sync)
                self.assertEqual(result.returncode, 1)
                self.assertIn(str(directory), result.stderr)
                self.assertIn("JSON 文件", result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(parent_storyboard.read_text(encoding="utf-8"), "original parent storyboard")
                self.assertEqual(child_storyboard.read_text(encoding="utf-8"), "original child storyboard")

    def test_missing_input(self):
        for sync in (False, True):
            with self.subTest(sync=sync), tempfile.TemporaryDirectory() as td:
                missing = Path(td) / "episodes.json"
                result = self.run_cli(missing, sync)
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"找不到文件: {missing}", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_valid_file(self):
        for sync in (False, True):
            with self.subTest(sync=sync), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                path = root / "episodes.json"
                storyboard = root / "03_分镜脚本.md"
                path.write_text(json.dumps(make_project(make_prompt(VALID_TWO))), encoding="utf-8")
                result = self.run_cli(path, sync)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("质检全部通过", result.stdout)
                self.assertEqual(result.stderr, "")
                self.assertEqual(storyboard.exists(), sync)
                if sync:
                    self.assertIn("[Shot 1]", storyboard.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
