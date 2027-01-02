import ast
import codecs
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VALIDATOR = ROOT / "scripts" / "validate_and_export.py"
COLAB = ROOT / "colab" / "run_from_json_cell.py"


def load_colab_project(path):
    # Execute the cell's real input assignment without starting the renderer.
    tree = ast.parse(COLAB.read_text(encoding="utf-8"))
    assignments = [
        node for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "project"
                for target in node.targets)
    ]
    if len(assignments) != 1:
        raise AssertionError("Expected exactly one Colab project assignment")
    namespace = {"JSON_PATH": path, "json": json}
    exec(compile(ast.Module(body=assignments, type_ignores=[]), str(COLAB), "exec"),
         namespace)
    return namespace["project"]


class StoryboardUTF8Test(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "episodes.json"
        self.md = self.path.with_name("03_\u5206\u955c\u811a\u672c.md")
        self.project = {
            "project_name": "测试\ufeff故事",
            "project_slug": "encoding-test",
            "style_prefix": "synthetic",
            "video_config": {"fps": 24, "video_frames": 124, "width": 864, "height": 480},
            "characters": [{"code": "S1"}],
            "shots": [{
                "id": "shot_1", "episode": 1, "shot_index": 1,
                "title": "标题\ufeff内", "scene_id": "scene_1", "seed": 42,
                "use_prev_last_frame": False,
                "prompt": (
                    "integrated_multimodal_description:\n[Shot 1] A room.\n"
                    "overall_soundscape:\nQuiet.\nnon_diegetic_music:\nNone."
                ),
            }],
        }
        self.payload = json.dumps(self.project, ensure_ascii=False).encode("utf-8")

    def validate(self, content):
        self.path.write_bytes(content)
        return subprocess.run(
            [sys.executable, str(VALIDATOR), str(self.path), "--sync-md"],
            capture_output=True, encoding="utf-8", check=False,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )

    def test_validator_accepts_single_bom_and_preserves_output(self):
        plain = self.validate(self.payload)
        self.assertEqual(plain.returncode, 0, plain.stderr)
        plain_md = self.md.read_bytes()
        bom = self.validate(codecs.BOM_UTF8 + self.payload)
        self.assertEqual(bom.returncode, 0, bom.stderr)
        self.assertEqual(bom.stdout, plain.stdout)
        self.assertEqual(bom.stderr, plain.stderr)
        self.assertEqual(self.md.read_bytes(), plain_md)
        self.assertIn("测试\ufeff故事".encode(), plain_md)
        self.assertIn("标题\ufeff内".encode(), plain_md)
        self.assertEqual(self.path.read_bytes(), codecs.BOM_UTF8 + self.payload)

    def test_colab_accepts_single_bom_and_preserves_string_values(self):
        for prefix in (b"", codecs.BOM_UTF8):
            with self.subTest(prefix=prefix):
                self.path.write_bytes(prefix + self.payload)
                self.assertEqual(load_colab_project(self.path), self.project)

    def invalid_payloads(self):
        return (
            (codecs.BOM_UTF8 * 2 + self.payload, json.JSONDecodeError),
            (codecs.BOM_UTF8 + b'{"project":', json.JSONDecodeError),
            (b'{"project":', json.JSONDecodeError),
            (codecs.BOM_UTF8 + b'{"project": "\xff"}', UnicodeDecodeError),
            (b'{"project": "\xff"}', UnicodeDecodeError),
        )

    def test_validator_rejects_invalid_input_without_overwriting_markdown(self):
        self.md.write_bytes(b"existing storyboard")
        for content, _ in self.invalid_payloads():
            with self.subTest(content=content[:20]):
                result = self.validate(content)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.md.read_bytes(), b"existing storyboard")
                self.assertEqual(self.path.read_bytes(), content)

    def test_colab_rejects_invalid_input(self):
        for content, error in self.invalid_payloads():
            with self.subTest(content=content[:20]):
                self.path.write_bytes(content)
                with self.assertRaises(error):
                    load_colab_project(self.path)


if __name__ == "__main__":
    unittest.main()
