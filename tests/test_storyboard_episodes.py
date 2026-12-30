import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "validate_and_export.py"

spec = importlib.util.spec_from_file_location("validate_and_export", SCRIPT)
validate_and_export = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validate_and_export)


def make_project(episodes):
    return {
        "project_name": "test",
        "style_prefix": "style",
        "video_config": {"fps": 24, "video_frames": 124},
        "shots": [
            {
                "id": f"shot_{index}",
                "episode": episode,
                "shot_index": index,
                "title": f"title {index}",
                "scene_id": f"scene_{index}",
                "seed": index,
                "use_prev_last_frame": False,
                "prompt": "integrated_multimodal_description:\n[Shot 1] test",
            }
            for index, episode in enumerate(episodes, start=1)
        ],
    }


def parse_overview(result):
    section = result.split("## 分镜总览表", 1)[1].split("\n---", 1)[0]
    lines = [line for line in section.splitlines() if line.startswith("|")]
    header = [cell.strip() for cell in lines[0].strip("|").split("|")]
    separator = [cell.strip() for cell in lines[1].strip("|").split("|")]
    rows = [
        [cell.strip() for cell in line.strip("|").split("|")]
        for line in lines[2:]
    ]
    return header, separator, rows


class StoryboardEpisodeTest(unittest.TestCase):
    def test_episode_column_count_and_header(self):
        header, separator, _ = parse_overview(
            validate_and_export.render_storyboard_md(make_project([1]))
        )
        self.assertEqual(header[0], "集数")
        self.assertEqual(len(header), len(separator))
        self.assertEqual(len(header), 8)

    def test_episode_matches_source_in_overview_and_details(self):
        fixtures = {
            "single episode": [1],
            "multiple episodes": [1, 2, 3],
            "interleaved order": [2, 1, 2, 1],
            "two-digit episodes": [10, 12],
        }
        for label, episodes in fixtures.items():
            with self.subTest(label):
                project = make_project(episodes)
                result = validate_and_export.render_storyboard_md(project)
                header, _, rows = parse_overview(result)
                self.assertEqual(
                    header,
                    ["集数", "镜头 ID", "标题", "场景", "衔接模式", "Seed", "说话人", "台词预览"],
                )
                self.assertEqual(len(rows), len(project["shots"]))
                for row, shot in zip(rows, project["shots"]):
                    self.assertEqual(len(row), len(header))
                    self.assertEqual(row[0], f"`{shot['episode']}`")
                    self.assertEqual(row[1], f"`{shot['id']}`")
                    section = result.split(f"## {shot['id']}｜", 1)[1]
                    section = section.split("\n## ", 1)[0]
                    self.assertIn(f"- **集数**：`{shot['episode']}`", section)


if __name__ == "__main__":
    unittest.main()
