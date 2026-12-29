import copy
import importlib.util
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "validate_and_export.py"
spec = importlib.util.spec_from_file_location("validate_and_export", SCRIPT)
validate_and_export = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validate_and_export)


class StoryboardDimensionsTest(unittest.TestCase):
    def test_effective_dimensions_per_shot(self):
        shot = {
            "title": "test", "scene_id": "scene", "seed": 1,
            "prompt": "prompt",
        }
        project = {
            "project_name": "test", "style_prefix": "style",
            "video_config": {"width": 864, "height": 480},
            "shots": [
                dict(shot, id="inherited"),
                dict(shot, id="portrait", width=480, height=864),
                dict(shot, id="width_only", width=640),
                dict(shot, id="height_only", height=960),
            ],
        }
        original = copy.deepcopy(project)
        result = validate_and_export.render_storyboard_md(project)
        self.assertIn("默认分辨率 `864x480`", result)
        for shot_id, dimensions in (
            ("inherited", "864x480"), ("portrait", "480x864"),
            ("width_only", "640x480"), ("height_only", "864x960"),
        ):
            with self.subTest(shot=shot_id):
                section = result.split(f"## {shot_id}｜", 1)[1].split("\n## ", 1)[0]
                self.assertIn(f"**分辨率**：`{dimensions}`", section)
        self.assertEqual(project, original)

    def test_missing_project_dimensions_use_generator_defaults(self):
        project = {
            "project_name": "test", "style_prefix": "style", "video_config": {},
            "shots": [{"id": "shot", "title": "test", "seed": 1, "prompt": "prompt"}],
        }
        result = validate_and_export.render_storyboard_md(project)
        self.assertIn("默认分辨率 `864x480`", result)
        self.assertIn("**分辨率**：`864x480`", result)


if __name__ == "__main__":
    unittest.main()
