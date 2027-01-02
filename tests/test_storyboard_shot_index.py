import unittest

from tests.test_validate_and_export import make_project, make_prompt, validate_and_export


def shot(shot_id, episode, shot_index, title="test shot"):
    return {
        "id": shot_id,
        "episode": episode,
        "shot_index": shot_index,
        "title": title,
        "scene_id": "scene_1",
        "seed": shot_index,
        "use_prev_last_frame": False,
        "prompt": make_prompt(f"<d>[Chinese] 台词{shot_index}</d>"),
    }


class DetailedShotIndexTest(unittest.TestCase):
    def render(self, shots):
        project = make_project()
        project["shots"] = shots
        return validate_and_export.render_storyboard_md(project)

    def test_custom_ids_show_their_own_nonconsecutive_indices(self):
        markdown = self.render([shot("intro", 1, 3), shot("S-A", 1, 7)])

        self.assertIn("- **镜头序号**：`3`", markdown)
        self.assertIn("- **镜头序号**：`7`", markdown)
        # The value comes from the JSON, not from the position of the shot.
        self.assertNotIn("- **镜头序号**：`1`", markdown)
        self.assertNotIn("- **镜头序号**：`2`", markdown)

    def test_a_repeated_index_in_another_episode_is_shown_as_it_is(self):
        markdown = self.render([shot("shot_1", 1, 1), shot("shot_1", 2, 1)])

        self.assertEqual(markdown.count("- **镜头序号**：`1`"), 2)

    def test_shot_order_titles_prompts_and_the_overview_table_are_unchanged(self):
        notes = [shot("second", 1, 9, title="第二镜"), shot("first", 1, 2, title="第一镜")]
        markdown = self.render(notes)

        # The order is the JSON order, and each heading keeps its id and title.
        self.assertLess(markdown.index("## second｜第二镜"), markdown.index("## first｜第一镜"))
        self.assertIn("## second｜第二镜", markdown)
        self.assertIn("## first｜第一镜", markdown)
        # Every prompt is still rendered once, in a fenced block.
        self.assertEqual(markdown.count("```text"), 2)
        self.assertIn("台词9", markdown)
        # The overview table keeps its header and one row per shot.
        self.assertIn(
            "| 镜头 ID | 标题 | 场景 | 衔接模式 | Seed | 说话人 | 台词预览 |",
            markdown,
        )
        table = markdown.split("## 分镜总览表\n", 1)[1].split("\n---\n", 1)[0]
        rows = [line for line in table.splitlines() if line.startswith("| `")]
        self.assertEqual(len(rows), 2)

    def test_the_index_line_sits_with_the_other_shot_details(self):
        markdown = self.render([shot("shot_1", 1, 4)])
        block = markdown.split("## shot_1｜test shot\n", 1)[1]

        self.assertTrue(block.startswith("\n- **镜头序号**：`4`\n- **场景**：`scene_1`"), block)


if __name__ == "__main__":
    unittest.main()
